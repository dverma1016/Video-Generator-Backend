"""Publishing text plus copy-ready prompts for making thumbnails in an external image AI."""
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from ..config import get_config
from . import packaging_check
from .explainer_story import clean
from .llm import Providers, ask_json

BANNED = re.compile(
    r"nud|naked|\bsex|erotic|lingerie|bikini|topless|cleavage|seduc|sensual|intimate|make[- ]?out|passionate|\blust|18\s*\+|\badult|lips|lip[- ]?lock|french kiss|bedroom|bed\b|shirtless|underwear",
    re.I,
)
SAFE_SCENE = "a huge glowing question mark and a golden lightbulb above the main subject of the video, drawn big and detailed, bright colourful background"
THUMB_STYLE = (
    "A professional, high-impact YouTube thumbnail illustration in the same polished cartoon style as the video: thick clean outlines, rich saturated colours, strong contrast, dramatic lighting. "
    "ONE focal point only: the MAIN SUBJECT (or the main person of the story with one strong, clear, readable facial emotion) is drawn big, sharp and simple (about 60 percent of the frame), in a colour that contrasts with the background. "
    "The background shows the real place of the story with only 2 or 3 big simple shapes, softly blurred, darker and calmer than the subject: no small details, no clutter, no crowd, no second subject "
    "(never a plain empty background, never a living room or a room with a TV). It must read instantly at the size of a postage stamp on a phone. "
    "No mascot and no character that is only there to react (people, animals and objects appear only when the story itself has them). "
    "Wide 16:9. Suitable for all ages. Flat, simple cartoon style: never realistic lips, skin, bodies or faces. No text, no letters, no numbers, no logos, no watermark."
)
EMOTIONS = {  # the feeling the thumbnail must trigger -> how the picture is lit and coloured
    "shock": "a sudden bright rim light, extreme contrast, red and yellow accents, a stunned, high-voltage energy",
    "fear": "dark, cold and ominous: deep shadows, low blue-grey light with a hint of red, a creeping dread",
    "danger": "black and deep red, harsh backlight, smoke, sparks or storm, a clear sense of threat",
    "curiosity": "a warm beam of light that reveals the subject, teal and orange palette, an intriguing half-hidden detail",
    "wonder": "glowing golden light, rays of light, teal and gold palette, a magical sense of discovery",
    "mystery": "deep blue and purple fog, a single glowing highlight, silhouettes and depth",
    "urgency": "hot orange and red, motion streaks, a dramatic tilted angle, a ticking-clock tension",
    "joy": "bright warm sunny colours, soft glow, playful energy",
    "calm": "soft pastel dawn light, a gentle gradient sky, peaceful space",
}
LAYOUTS = {  # where the subject and the words go (the words sit on the darker, calmer side of the picture)
    "subject_right": "Compose it with the main subject large on the RIGHT half of the frame; the LEFT third of the frame is the darker, calmer part of the scene (shadow, sky or depth) where big text will be placed.",
    "subject_left": "Compose it with the main subject large on the LEFT half of the frame; the RIGHT third of the frame is the darker, calmer part of the scene (shadow, sky or depth) where big text will be placed.",
    "subject_center_text_top": "Compose it with the main subject large in the centre and lower two thirds; the TOP third of the frame is the darker, calmer part of the scene (sky, shadow or depth) where big text will be placed.",
    "subject_center_text_bottom": "Compose it with the main subject large in the centre and upper two thirds; the BOTTOM third of the frame is the darker, calmer part of the scene (ground, shadow or depth) where big text will be placed.",
}
LAYOUT_ORDER = ("subject_right", "subject_left", "subject_center_text_bottom", "subject_center_text_top")
ACCENTS = {"yellow": "&H0000E5FF&", "orange": "&H00008CFF&", "red": "&H003C3CFF&", "cyan": "&H00FFDC00&", "green": "&H0078FF3C&", "white": "&H00FFFFFF&"}
EMOTION_ACCENT = {"shock": "yellow", "fear": "red", "danger": "yellow", "curiosity": "orange", "wonder": "yellow", "mystery": "cyan", "urgency": "yellow", "joy": "orange", "calm": "green"}
FONTS = {  # the look of the English words (all free Google fonts in assets/fonts, SIL Open Font Licence / Apache)
    "impact": "Anton", "bold": "Poppins ExtraBold", "clean": "Bebas Neue",
    "comic": "Bangers", "playful": "Luckiest Guy", "heavy": "Archivo Black", "block": "Bungee", "drama": "Anton", "story": "Luckiest Guy",
}
HINDI_FONTS = {  # the same moods for Hindi (Devanagari) words
    "impact": "Khand", "bold": "Poppins Black", "clean": "Hind", "comic": "Yatra One", "playful": "Yatra One",
    "heavy": "Khand", "block": "Khand", "drama": "Rozha One", "story": "Kalam",
}
FONT_WIDTH = {"Anton": 0.47, "Bebas Neue": 0.44, "Poppins ExtraBold": 0.70, "Poppins Black": 0.72, "Bangers": 0.50, "Luckiest Guy": 0.72,
              "Archivo Black": 0.74, "Bungee": 0.80}  # the width of one capital as a share of the font size
HINDI_WIDTH = {"Khand": 0.40, "Poppins Black": 0.45, "Hind": 0.45, "Yatra One": 0.50, "Rozha One": 0.52, "Kalam": 0.48}
STYLES = ("box", "outline", "tilt", "glow")  # how the words are drawn: the key words in a coloured box, a thick outline, tilted for energy, or with a coloured glow
FONT_ORDER = ("impact", "bold", "clean")
MATURE_TOPIC = re.compile(r"attract|aakarshan|aakarshit|desire|dark psychology|chemistry|taboo|khinch", re.I)
NOIR_STYLE = (
    "A dark, cinematic, moody YouTube thumbnail for a grown-up audience, in a stylised flat cartoon illustration look: deep black and warm amber lighting, strong shadows (film noir), a glowing golden accent, "
    "a very large subject on the right two thirds, a simple dark empty area on the left third, an intriguing, mysterious feeling with high tension and curiosity. Wide 16:9. "
    "Advertiser friendly: no people touching or posing, no skin, no lips, no bodies, no realistic faces. No text, no letters, no numbers, no logos, no watermark."
)
NOIR_SCENE = "a huge glowing golden brain facing a half drawn heart with a glowing question mark floating between them, in dark amber light, deep black background"
NOIR_HINT = (
    "\n\nTHUMBNAIL STYLE FOR THIS VIDEO: dark, cinematic, grown-up and mysterious (black and amber noir, one golden glow), full of tension and curiosity, a cartoon illustration without any mascot. "
    "Scenes such as a glowing brain facing a heart, a mirror that reflects a neural network, a heart split from a brain. Texts of 2 to 3 bold words like 'NOT YOUR CHOICE' or 'DIMAAG KA KHEL?'. Never an intimate pose."
)
VARIANTS = ("", " Show the subject from very close, as a dramatic close-up with a glowing highlight.", " Show a surprising comparison or a cut-away: the outside and the inside of the subject, or before and after.", " A dramatic low-angle view of the subject with strong rim lighting and a sense of wonder.")


class ThumbConcept(BaseModel):
    text: str = ""  # the whole headline as one line (big + small)
    scene: str
    big: str = ""  # the hook line, drawn huge: 1-4 words
    small: str = ""  # the line that completes the meaning, drawn smaller: 3-8 words
    why: str = ""
    emotion: str = ""  # shock, fear, danger, curiosity, wonder, mystery, urgency, joy, calm
    background: str = ""  # the real place and moment, with details that belong to the situation
    layout: str = ""  # one of LAYOUTS
    font: str = ""  # one of FONTS (the mood of the lettering)
    accent: str = ""  # the colour of the key words
    style: str = ""  # one of STYLES: how the words are drawn


class HindiTags(BaseModel):
    tags: list[str] = []


class LongMetadata(BaseModel):
    titles: list[str] = Field(min_length=1)
    title_notes: list[str] = []
    description: str
    hashtags: list[str] = []
    tags: list[str] = []
    pinned_comment: str = ""
    thumbnail_text: str = ""
    thumbnails: list[ThumbConcept] = []
    upload_time: str = ""
    category: str = ""
    shorts_ideas: list[str] = []
    strategy: str = ""
    thumbnail_prompts: list[str] = []  # copy into any external image AI; this project never renders thumbnails
    packaging_notes: list[str] = []  # what the packaging gate (services/packaging_check.py) still dislikes after the second try: shown next to the kit


PROMPT = """You are a YouTube growth strategist for a {language} explainer channel with a friendly cartoon guide called {character}. You get (1) RESEARCH: what people search for on YouTube and which videos on this topic already do well, and (2) the finished video's title, hook and sections. Write the upload package that gives this video the best honest chance to be clicked and watched to the end.

Use the research: take the WORDS people really search for and the patterns that top videos share (question form, curiosity, numbers, length), but never copy a title word for word.

TITLES (`titles`: exactly 5, each at most 95 characters; `title_notes`: one short reason for each)
- Lead with the strongest complete, topic-specific promise from the finished script. Name the subject or central event early. Give each option a distinct angle, such as the strongest question, an unexpected finding, or a natural search phrase. Use research keywords only where they read naturally and match the video's actual subject. Read each title aloud and rewrite any phrase that sounds like disconnected keywords. Prefer concise titles and keep every option grammatically complete.
- Write the titles in Hinglish: Hindi spoken in Roman (English) letters, the way Indians type and search on YouTube. 4 in Hinglish and 1 in plain English. Do NOT use Devanagari in titles. The video must keep the promise: no misleading claims, no ALL CAPS shouting. Use everyday words people search for (kiss, science, brain), never textbook Hindi words.
- CONCRETE (checked by code afterwards, a failing one is rejected): every title and every thumbnail headline contains a NUMBER or at least TWO different words that belong to this video's own subject (its event, place, object or person). Never start with a pointing word (ye, yeh, wo, is, this, that) and never write a vague promise such as "X se kya nikla?" or "Ye kaise hai?". The best result this channel ever had: title "A Couple Survived Nearly Four Months at Sea Whale Hit" with the thumbnail words "31 FOOT" and a whale hitting a boat. Titles at most 70 characters.
- BANNED in titles (worn-out phrases viewers scroll past): "sach jaan kar hairan ho jaoge", "hairan ho jaoge", "amazing secrets", "secret", "raaz", "rahasya", "shocking", "you won't believe", "is video mein", "must watch", and empty words like "amazing" or "incredible" without the fact that makes it so.
DESCRIPTION (`description`): the first two lines are what shows before "more": a strong hook with the main keyword. Then 3-4 sentences on what the video explains (no spoiler of the best fact), one question for the comments and a short call to like and subscribe. {description_rule} Plain text, no markdown; do NOT write chapters (they are added separately).
HASHTAGS (`hashtags`): 3 to 5 items starting with # (the first three show above the title, so make them the most relevant).
TAGS (`tags`): 18 to 24 keywords without #, a mix of languages: about 60% in Roman letters (English and Hinglish, the way people type them) and about 40% in Hindi (Devanagari), so both kinds of searches find the video. First the exact phrases people search for (copy them from the research), then the words top videos use, then broader topic words. Use the research, not generic tags; the total length stays under 450 characters.
PINNED COMMENT (`pinned_comment`): one engaging question. THUMBNAIL TEXT (`thumbnail_text`): the best of your thumbnail texts.
THUMBNAILS (`thumbnails`: exactly 3 different ideas)
- The thumbnail HEADLINE is a real, complete headline in {thumb_language} that tells the story of THIS video at a glance, the way big story channels write it: someone who has not seen the video must understand what happened and want to know more. It has two lines of different size:
  - `big`: the hook, drawn HUGE: 1 to 4 words (at most 22 letters): the most gripping part of this story - its key number, its turning point or its strongest emotion word.
  - `small`: drawn smaller next to it: 3 to 8 words (at most 42 letters) that complete the meaning, so `big` + `small` read together as ONE clear sentence or question about this video.
  - `text`: `big` and `small` joined with one space.
  Examples of the shape (never reuse them): a man trapped under a boulder -> big "127 GHANTE", small "patthar ke neeche phansa raha haath"; or big "KHUD KAATA HAATH", small "zinda bachne ke liye". A billionaire who gave everything away -> big "8 ARAB DOLLAR DAAN", small "aur khud kiraye ke ghar mein". A heart video -> big "1 LAKH BAAR", small "roz dhadakta hai aapka dil".
  - Use a single complete question or line when that reads better on a phone. In that case put it in `text` and leave `big` and `small` empty. Read the title, thumbnail headline and scene together: the title names the niche subject, the headline asks or adds something specific, and the scene visibly answers what the headline refers to. Rewrite fragments, disconnected keywords, unnatural Hinglish, and repeated title copy.
  - FORBIDDEN because they are empty cliches: secret, raaz, rahasya, hidden, amazing, shocking, truth, trick(s), magic, राज़, रहस्य, सच, जादू. Each of the three headlines uses a DIFFERENT fact and a different shape.
- `scene`: ONE English sentence (up to 45 words) for the picture. It MUST show the ONE thing this video is really about, at its most dramatic moment (the key fact or event the viewer will learn), so the picture alone tells the story. It shows the video's MAIN SUBJECT exactly as the video explains it (name it, for example "a glowing human heart cut open showing its four chambers and valves" or "a stone age couple's cave painting of a kiss"), big and simple, ONE focal point, and NO mascot or reacting character. When the video tells the story of a person (see PEOPLE OF THE STORY below), at least one idea shows that person's face big and close with one strong, clear emotion (shock, fear, hope), named exactly as listed so their look can be kept. Use the KEY VISUALS below as the source of what the subject looks like. The three ideas show three different angles of the SAME subject (a close-up, a comparison or cut-away, a surprising detail), never three different topics, never a living room, never a plain background.
- `emotion`: the ONE feeling the viewer must have at first sight, one of: shock, fear, danger, curiosity, wonder, mystery, urgency, joy, calm. Choose what fits what the viewer will really feel about this subject; use different emotions for the three ideas when the topic allows it.
- `background`: ONE short English sentence about the real place and moment of this situation, told with only 2 or 3 BIG simple shapes and the light or weather (for a storm survival story: a dark cave mouth and sheets of rain; for the heart: dark red glowing vessels). Soft, blurred and calmer than the subject; no small details. Its light and colours match the emotion. Never a living room, never a plain background.
- `layout`: where the subject and the words go: subject_right (subject on the right, words on the left), subject_left, subject_center_text_top or subject_center_text_bottom. Use a different layout for each of the three ideas.
- `font`: the mood of the lettering, one of: impact (tall condensed capitals: shock, hard facts), heavy (very thick and wide: big numbers, power), block (bold geometric display: tech, space, science), bold (heavy and friendly: curiosity), comic (hand-drawn comic-book capitals: fun, surprise), playful (round cartoon letters: joy, kids, food), drama (tall and serious: history, war, mystery), story (warm storybook letters: emotional stories), clean (slim capitals: calm, fear). The Hindi words get a matching trendy Hindi font automatically. Choose what fits THIS video's topic and feeling; use a different font for each of the three ideas.
- `style`: how the words are drawn, one of: box (the key words in a bright coloured box: numbers, facts), outline (white letters with a thick black outline: shock, clean statements), tilt (slightly tilted letters: energy, surprise, fun), glow (letters with a coloured glow: space, night, mystery, wonder). Use a different style for each of the three ideas.
- `accent`: the colour of the key words: yellow, orange, red, cyan, green or white; the one that stands out most against that background.
- HARD RULE for `scene`: the picture must be suitable for all ages. No nudity, no sexual or suggestive poses, no violence, no gore, no blood. No real famous person (a person of the story may appear, drawn as the same cartoon character as in the video). A romantic topic is shown with cartoon characters, hearts, a brain, science icons or an amazed {character}, never an intimate pose.
- `why`: a few words.
UPLOAD TIME (`upload_time`): the best day and time in India (IST) for this audience, one sentence. CATEGORY (`category`): the best YouTube category.
SHORTS IDEAS (`shorts_ideas`): 3 one-sentence hooks that can be cut from this video as Shorts to bring viewers to it.
STRATEGY (`strategy`): 3-4 sentences in simple Hinglish: which title and thumbnail you expect to work best and why (use the research), and the one thing that matters most for retention. Be honest that nobody can promise views.

Return only JSON matching the schema."""


def norm(value: str, allowed) -> str:
    key = (value or "").strip().lower().replace(" ", "_")
    return key if key in allowed else ""


def design_of(concept: "ThumbConcept", index: int = 0, variant: int = 0) -> dict:
    """The complete design of one thumbnail: what the model chose, and sensible defaults (three different layouts and fonts) for what it left out. A new version (variant > 0) moves on to the next layout and font."""
    emotion = concept.emotion if concept.emotion in EMOTIONS else "curiosity"
    layout = concept.layout if concept.layout in LAYOUTS else LAYOUT_ORDER[index % 3]
    font = concept.font if concept.font in FONTS else FONT_ORDER[index % 3]
    accent = concept.accent if concept.accent in ACCENTS else EMOTION_ACCENT[emotion]
    style = concept.style if concept.style in STYLES else STYLES[index % len(STYLES)]
    if variant:
        order = list(FONTS)
        layout, font = LAYOUT_ORDER[(LAYOUT_ORDER.index(layout) + variant) % 4], order[(order.index(font) + variant) % len(order)]
        style = STYLES[(STYLES.index(style) + variant) % len(STYLES)]
    return {"emotion": emotion, "layout": layout, "font": font, "accent": accent, "style": style}


def safe_scene(scene: str, character: str) -> str:
    scene = clean(scene)
    return scene if scene and not BANNED.search(scene) else SAFE_SCENE.format(character=character)


def fit_words(text: str, most_words: int, most_letters: int) -> str:
    """The first words of a phrase that fit (never cut inside a word)."""
    kept: list[str] = []
    for word in " ".join((text or "").split()).split(" "):
        if not word or len(kept) >= most_words or len(" ".join([*kept, word])) > most_letters:
            break
        kept.append(word)
    return " ".join(kept)


def fallback_concepts(script: dict, character: str) -> list[ThumbConcept]:
    """Use the video's own facts and subject when model concepts are missing."""
    title = " ".join((script.get("title_hindi") or script["title"]).split())
    labels = [" ".join(str(beat["show_label"]).split()) for section in script.get("sections", []) for beat in section.get("beats", []) if beat.get("show_label")]
    scenes = [subject_scene(script, character, index) for index in range(3)]
    concepts = []
    for index, scene in enumerate(scenes):
        if 0 < index <= len(labels):  # the other ideas each show one key fact of the video (its own words, never mixed with the title)
            headline = labels[index - 1]
        else:
            headline = title
        concepts.append(ThumbConcept(text=headline, scene=scene))
    return concepts


DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def roman_enough(meta: "LongMetadata") -> bool:
    """Titles and the description are Hinglish in Roman letters (a word or two of Devanagari is tolerated in the description)."""
    if any(DEVANAGARI.search(title) for title in meta.titles):
        return False
    letters = [char for char in meta.description if char.isalpha()]
    return not letters or sum(bool(DEVANAGARI.match(char)) for char in letters) / len(letters) < 0.05


def hindi_tag_topup(tags: list[str], script: dict, providers: Providers) -> list[str]:
    """Keeps about 40% of the tags in Hindi (Devanagari): when the model wrote too few, one small extra call asks for them."""
    if sum(bool(DEVANAGARI.search(tag)) for tag in tags) >= 6:
        return tags
    system = "You write YouTube search keywords in Hindi (Devanagari script), the way Indians really search, with everyday words such as किस, साइंस, ब्रेन."
    user = f"Video: {script.get('title', '')} / {script.get('title_hindi', '')}. Give 8 different Hindi (Devanagari) search keywords or short phrases for it, each under 40 characters."
    try:
        extra = HindiTags.model_validate_json(ask_json(providers, system, user, HindiTags.model_json_schema())).tags
    except Exception:  # the tags are still fine without them
        extra = []
    used = sum(len(tag) + 1 for tag in tags)
    for tag in (clean(item).lstrip("#") for item in extra + [script.get("title_hindi", "")]):
        if tag and DEVANAGARI.search(tag) and tag not in tags and used + len(tag) + 1 <= 480:
            tags = [*tags, tag]
            used += len(tag) + 1
    return tags


def dynamic_tags(model_tags: list[str], research: dict | None) -> list[str]:
    """Tags that follow the research: what people really type into YouTube first, then the model's tags, then the words top videos share."""
    research = research or {}
    suggestions = [clean(item).lstrip("#").lower() for item in research.get("suggestions", [])[:10]]
    common = [clean(item).lstrip("#").lower() for item in research.get("common_tags", [])[:8]]
    kept, seen, size = [], set(), 0
    for tag in suggestions + [clean(item).lstrip("#") for item in model_tags] + common:
        key = tag.lower()
        if tag and key not in seen and size + len(tag) + 1 <= 480:
            seen.add(key)
            kept.append(tag)
            size += len(tag) + 1
    return kept


TITLE_CLICHE = re.compile(  # worn-out title phrases viewers scroll past (titles only; the thumbnail words have CLICHE below)
    r"hairan\s+ho\s+ja(?:o|oge|yenge|aoge)|sach\s+jaan\s*kar|amazing\s+secrets?|\bsecrets?\b|\braaz\b|\braz\b|rahasya|shocking|you\s+won'?t\s+believe|is\s+video\s+(?:mein|me)\b|must\s+watch",
    re.I,
)
CLICHE = re.compile(r"secret|\braaz\b|\braz\b|rahasya|hidden|amazing|shocking|truth|\btricks?\b|magic|राज़|राज\b|रहस्य|सच\b|ट्रिक|जादू", re.I)


ROOM = re.compile(r"living[- ]?room|\bTV\b|television|\bscreen|sofa|couch|cozy|bedroom|\blamp", re.I)


def subject_scene(script: dict, character: str, index: int) -> str:
    """A scene about the video's own subject, for an idea whose picture drifted into a living room or a TV (the topic, its real surroundings, three different angles)."""
    labels = [" ".join(str(beat["show_label"]).split()) for section in script.get("sections", []) for beat in section["beats"] if beat.get("show_label")]
    fact = labels[index % len(labels)] if labels else ""
    angle = ("a big, detailed hero view", "a dramatic close-up with a glowing highlight", "a cut-away that shows the inside and the outside")[index % 3]
    return (f"{angle} of the subject of the video \"{script.get('title', '')}\"{(': ' + fact) if fact else ''}, drawn big and detailed in its real surroundings in depth, exactly as the video shows it")


FILLER = {"of", "the", "a", "an", "ka", "ki", "ke", "का", "की", "के", "है", "हैं"}


def short_label(label: str) -> str:
    """A headline fact as at most 4 words: filler words go first, so the end of the phrase is never cut off."""
    words = label.split()
    if len(words) > 4:
        words = [word for word in words if word.lower() not in FILLER] or words
    return " ".join(words[:4])


def thumb_words(text: str) -> str:
    """Thumbnail words: at most 3, or 4 very short ones that fit in 20 letters ("4 CHAMBERS, 1 PUMP"), so a phrase is never cut in the middle when it is short."""
    words = text.split()
    return " ".join(words) if len(words) <= 3 or (len(words) == 4 and len(" ".join(words)) <= 20) else " ".join(words[:3])


def fresh_texts(concepts: list["ThumbConcept"], script: dict) -> list["ThumbConcept"]:
    """A thumbnail text that is an empty cliche ("... ka secret"), or that repeats another one, is replaced by a headline fact of the video itself (its on-screen label).
    Keep complete phrasing in either layout."""
    labels = [" ".join(str(beat["show_label"]).split()) for section in script["sections"] for beat in section["beats"] if beat.get("show_label")]
    seen: set[str] = set()
    for concept in concepts:
        if concept.big.strip():
            big, small = concept.big.strip(), concept.small.strip()
            if CLICHE.search(small):
                small = ""
            if (CLICHE.search(big) or big.lower() in seen) and labels:
                big, small = short_label(labels.pop(0)), ""  # the small line belonged to the old big line
            seen.add(big.lower())
            concept.big, concept.small, concept.text = big, small, f"{big} {small}".strip()
            continue
        text = concept.text.strip()
        if (CLICHE.search(text) or text.lower() in seen) and labels:
            text = short_label(labels.pop(0))
        seen.add(text.lower())
        concept.text = text
    return concepts


def key_visuals(script: dict) -> str:
    """What the video really shows (the picture notes of its biggest moments), so the thumbnail can show the same subject."""
    lines = []
    for section in script["sections"]:
        for index, beat in enumerate(section["beats"]):
            if beat.get("impact") or beat.get("show_label") or index == 0:
                prompt = " ".join(str(beat.get("image_prompt", "")).split())[:160]
                if prompt:
                    lines.append(f"- {' '.join(beat['text'].split())[:90]} => picture: {prompt}")
    labels = [" ".join(str(beat["show_label"]).split()) for section in script["sections"] for beat in section["beats"] if beat.get("show_label")]
    facts = ("\n\nKEY FACTS (the video's own headline facts; take the thumbnail words from them):\n" + "\n".join(f"- {label}" for label in labels[:10])) if labels else ""
    visuals = ("\n\nKEY VISUALS (what the pictures of the video show):\n" + "\n".join(lines[:14])) if lines else ""
    people = (script.get("cast") or {}).get("people", [])
    cast = ("\n\nPEOPLE OF THE STORY (their look is fixed; name them exactly like this in a `scene`):\n" + "\n".join(f"- {person['name']}: {person['look']}" for person in people[:4])) if people else ""
    return visuals + facts + cast


SHORT_NOTE = """

THIS VIDEO IS A YOUTUBE SHORT (vertical, under three minutes). Titles at most 60 characters, the hook in the first 4 words. The description is 2-3 short lines, then the line "#Shorts". The first hashtag is #Shorts. `thumbnails` may be left empty (YouTube shows a frame of the Short). `shorts_ideas`: 3 ideas for the next Shorts in this series."""


NO_HOST_META = (
    "\n\nTHIS CHANNEL HAS NO CARTOON GUIDE OR MASCOT: ignore every mention of the guide above. Titles, description and thumbnail scenes never mention or show a host character; "
    "a thumbnail scene shows only the subject of the story."
)


def build_metadata(script: dict, research_brief: str, language: str, character: str, chapters: str, research_data: dict | None = None, short: bool = False, no_character: bool = False) -> LongMetadata:
    authored = script.get("publish_package")
    if authored:
        title = authored["publish_title"]
        headline = authored["thumbnail_text"]
        description = "\n".join(line.strip() for line in authored["publish_description"].split(r"\n"))
        if chapters and not short:
            description += "\n\n" + chapters
        hashtags = [item.strip() for item in authored.get("publish_hashtags", "").split(",") if item.strip()]
        if short:
            hashtags = ["#Shorts", *[tag for tag in hashtags if tag.lower() != "#shorts"]]
        found = packaging_check.audit([title], [headline], script)
        return LongMetadata(
            packaging_notes=packaging_check.notes(found, [title], [headline]),
            titles=[title], title_notes=["Title supplied with the script."],
            description=description, tags=dynamic_tags(authored.get("publish_tags", "").split(","), None),
            hashtags=hashtags[:5], thumbnail_text=headline, category="Education",
            thumbnails=[ThumbConcept(
                text=headline, scene=safe_scene(authored["thumbnail_scene"], character),
                emotion="mystery", layout="subject_right", font="block", accent="orange",
            )],
        )
    config = get_config()
    hindi = language == "hi"
    system = PROMPT.format(
        language="Hindi" if hindi else "English", character=character, thumb_language="Hindi (Devanagari) or simple Hinglish" if hindi else "English",
        description_rule="Write the description in simple Hinglish (Hindi in Roman letters, easy everyday words, short sentences, no Devanagari), and end with one English line of keywords." if hindi else "Write it in English.",
    )
    request = (
        f"{research_brief}\n\nVIDEO\ntitle: {script['title']}\ntitle in Hindi: {script.get('title_hindi', '')}\nhook: {script.get('hook', '')}\n"
        "sections (opening and reveal beats):\n" + "\n".join(
            f"- {section['heading']}: " + " ".join(
                beat["text"] for index, beat in enumerate(section["beats"]) if index == 0 or beat.get("impact")
            )
            for section in script["sections"]
        ) + key_visuals(script)
    )
    if short:
        system += SHORT_NOTE
    if no_character:
        system += NO_HOST_META
    providers = Providers("", "", "" if config.groq_api_key else config.gemini_api_key, config.gemini_text_model, config.groq_api_key, config.groq_model)  # Groq first and alone when it has a key: Gemini's free quota is usually used up by the story and the voice, and waiting for it left the kit empty
    schema = LongMetadata.model_json_schema()
    try:
        meta = LongMetadata.model_validate_json(ask_json(providers, system, request, schema))
    except (RuntimeError, ValueError) as first_error:
        if not (config.groq_api_key and config.gemini_api_key):
            raise
        # Groq could not give usable JSON: Gemini is the backup, then Groq once more (its answer differs every time). Both errors are kept so the real cause is visible.
        gemini = Providers("", "", config.gemini_api_key, config.gemini_text_model, "", "")
        groq = Providers("", "", "", "", config.groq_api_key, config.groq_model)
        errors = [f"Groq: {str(first_error)[:150]}"]
        meta = None
        for backup, name in ((gemini, "Gemini"), (groq, "Groq again")):
            try:
                meta = LongMetadata.model_validate_json(ask_json(backup, system, request, schema))
                providers = backup
                break
            except (RuntimeError, ValueError) as exc:
                errors.append(f"{name}: {str(exc)[:150]}")
        if meta is None:
            raise RuntimeError(" | ".join(errors)) from None
    if hindi and not roman_enough(meta):  # the model wrote Devanagari titles or description: ask once more, firmly
        again = request + (
            "\n\nIMPORTANT: your last answer used Devanagari in the titles or the description. Write EVERY title and the WHOLE description in Roman (English) letters only, "
            "Hinglish such as 'Insaan ne Kiss karna kyun shuru kiya?'. Devanagari is allowed only in some tags and in the thumbnail texts."
        )
        retry = LongMetadata.model_validate_json(ask_json(providers, system, again, LongMetadata.model_json_schema()))
        if roman_enough(retry) or not roman_enough(meta):
            meta = retry
    if sum(1 for title in meta.titles if not TITLE_CLICHE.search(title)) < 3:  # mostly worn-out titles: ask once more, firmly
        again = request + (
            "\n\nIMPORTANT: your titles used banned worn-out phrases (" + ", ".join(sorted({m.group(0).lower() for t in meta.titles if (m := TITLE_CLICHE.search(t))})) + "). "
            "Write 5 natural titles. Name the subject and use one specific fact, number or paradox from the video. None of the banned phrases."
        )
        try:
            retry = LongMetadata.model_validate_json(ask_json(providers, system, again, LongMetadata.model_json_schema()))
            if retry.titles:
                meta.titles, meta.title_notes = retry.titles, retry.title_notes
        except Exception:
            pass  # the cleaned titles below are used
    kept = [(title, note) for title, note in zip(meta.titles, [*meta.title_notes, *[""] * len(meta.titles)]) if clean(title) and not TITLE_CLICHE.search(title)]
    if kept:  # a worn-out title is dropped (when every title is worn out they stay, so the kit is never empty)
        meta.titles, meta.title_notes = [title for title, _ in kept], [note for _, note in kept]
    fitted = [(clean(title), clean(note)) for title, note in zip(meta.titles, [*meta.title_notes, *[""] * len(meta.titles)]) if 0 < len(clean(title)) <= 100]
    if not fitted:
        fitted = [(clean(script["title"])[:100], "Script title")]
    meta.titles, meta.title_notes = map(list, zip(*fitted[:5]))
    meta.hashtags = [tag for tag in ("#" + re.sub(r"\s+", "", item).lstrip("#") for item in meta.hashtags) if len(tag) > 1][:5]
    meta.tags = dynamic_tags(meta.tags, None)
    if hindi:
        meta.tags = hindi_tag_topup(meta.tags, script, providers)
    concepts = [ThumbConcept(text=clean(item.text), big=clean(item.big), small=clean(item.small), scene=subject_scene(script, character, i) if not clean(item.scene) or BANNED.search(item.scene) else clean(item.scene), why=clean(item.why), emotion=norm(item.emotion, EMOTIONS),
                             layout=norm(item.layout, LAYOUTS), font=norm(item.font, FONTS), style=norm(item.style, STYLES),
                             accent=norm(item.accent, ACCENTS), background="" if BANNED.search(item.background) or ROOM.search(item.background) else clean(item.background)[:300]) for i, item in enumerate(meta.thumbnails) if clean(item.text) or clean(item.big)]
    for extra in fallback_concepts(script, character):
        if len(concepts) >= 3:
            break
        concepts.append(extra)
    meta.thumbnails = fresh_texts([c.model_copy(update={"scene": subject_scene(script, character, i) if ROOM.search(c.scene) else c.scene}) for i, c in enumerate(concepts[:3])], script)
    meta.thumbnail_text = meta.thumbnails[0].text
    meta = packaging_gate(meta, script, system, request, providers)
    if short:
        meta.hashtags = ["#Shorts", *[tag for tag in meta.hashtags if tag.lower() != "#shorts"]][:5]
        meta.description = meta.description.rstrip() + ("" if "#shorts" in meta.description.lower() else "\n\n#Shorts")
        return meta
    meta.description = meta.description.rstrip() + "\n\n" + chapters
    return meta


FONT_WORDS = {
    "impact": "tall, condensed, heavy capital letters (like Anton)", "heavy": "very thick, wide, heavy letters (like Archivo Black)",
    "block": "bold geometric display letters (like Bungee)", "bold": "heavy, rounded, friendly letters (like Poppins Black)",
    "comic": "hand-drawn comic-book capitals (like Bangers)", "playful": "round, bouncy cartoon letters (like Luckiest Guy)",
    "drama": "tall, serious cinematic capitals", "story": "warm storybook letters", "clean": "slim, elegant capitals (like Bebas Neue)",
}
STYLE_WORDS = {
    "box": "put the key words in a bright {accent} box with black letters, the rest in white letters with a thick black outline",
    "outline": "white letters with a very thick black outline and a strong drop shadow, the key word in {accent}",
    "tilt": "slightly tilted letters for energy, white with a thick black outline, the key word in {accent}",
    "glow": "white letters with a soft {accent} glow behind them",
}
SIDE_WORDS = {"subject_right": "the main subject big on the right, the text on the left", "subject_left": "the main subject big on the left, the text on the right",
              "subject_center_text_top": "the main subject big in the centre, the text across the top", "subject_center_text_bottom": "the main subject big in the centre, the text across the bottom"}


HEADLINE_SIZES = {  # how big the two lines are, from the feeling of the situation
    "shock": "the big line HUGE and very heavy (together the lines fill about 40% of the picture height), the small line about one third of its size",
    "fear": "the big line HUGE and heavy (together the lines fill about 40% of the picture height), the small line about one third of its size",
    "danger": "the big line HUGE and heavy (together the lines fill about 40% of the picture height), the small line about one third of its size",
    "urgency": "the big line HUGE and heavy (together the lines fill about 40% of the picture height), the small line about one third of its size",
    "curiosity": "the big line large and bold (together the lines fill about 32% of the picture height), the small line about half its size",
    "mystery": "the big line large and bold (together the lines fill about 32% of the picture height), the small line about half its size",
    "wonder": "the big line large and bold (together the lines fill about 32% of the picture height), the small line about half its size",
    "joy": "the big line medium-large and friendly (together the lines fill about 26% of the picture height), the small line about 60% of its size",
    "calm": "the big line medium-large and calm (together the lines fill about 26% of the picture height), the small line about 60% of its size",
}


def headline_instruction(concept: "ThumbConcept", emotion: str, look: str) -> str:
    """The words of the thumbnail: one big hook line and one smaller line that completes it, sized for the feeling of the situation."""
    big, small = concept.big.strip(), concept.small.strip()
    sizes = HEADLINE_SIZES.get(emotion, HEADLINE_SIZES["curiosity"])
    if big and small:
        return (f"Headline in TWO sizes, on the text side: the big line \"{big}\" and right under it the small line \"{small}\"; {sizes}. "
                f"Render each line exactly once, perfectly spelled, in {look}. Keep both lines inside the frame with a safe margin, never over the subject's face. Add no other words.")
    words = (big or concept.text).strip()
    single = {"shock": "HUGE and very heavy", "fear": "HUGE and heavy", "danger": "HUGE and heavy", "urgency": "HUGE and heavy", "joy": "medium-large and friendly", "calm": "medium-large and calm"}.get(emotion, "large and bold")
    return f"Headline: render exactly \"{words}\" once, {single}, perfectly spelled, in {look}. Add no other words."


CARTOON_LOCK = (  # an image AI given a story about real people draws real-looking humans unless it is told very clearly that this is a cartoon
    "STYLE LOCK: this is a hand-drawn 2D cartoon illustration in exactly the same style as the video's pictures - thick clean dark outlines, flat colours with one soft cel-shadow tone, "
    "simple rounded cartoon faces with big expressive eyes. It is a DRAWING, not a photo: never photorealistic, never a 3D or CGI render, never realistic human skin, pores, "
    "wrinkles, hair strands or a real-looking face. Every person in it is a cartoon character, drawn like the character reference images."
)
THUMB_ANATOMY = (
    "Correct anatomy for every character: one head, two arms, two hands with five fingers, two legs; the head and face fully inside the frame; two matching eyes looking the same way."
)


def external_thumbnail_prompt(concept: "ThumbConcept", script: dict, index: int = 0, bink_pose: str = "studio_assets/characters/bink/reference/host.png", character: bool = True,
                              people_refs: list[tuple[str, str]] | None = None, style_ref: str = "") -> str:
    """A self-contained prompt locked to the channel's cartoon look. `people_refs`: (name, file) of the ONE drawing of each story person's sheet that
    fits this thumbnail (attach it); `style_ref`: one picture of this video (the look to copy, for the channel without the host)."""
    design = design_of(concept, index)
    looks = [f"{item['name']} must look exactly like the real one: {item.get('look', '')}" for item in script.get("objects", []) if item.get("name", "").lower().split()[0] in (concept.scene + " " + concept.background).lower()]
    looks += [f"{person['name']}: {person['look']}" for person in (script.get("cast") or {}).get("people", []) if person["name"].split()[-1].lower() in concept.scene.lower()]
    attach = [f"attach {path} as {name}'s look reference (copy only the face, hair and clothes, drawn in the same cartoon style)" for name, path in (people_refs or [])]
    if not character:  # the Bink AI channel: no host and no channel style sheet; the subject of the story is the picture
        parts = [
            "Create one finished YouTube thumbnail in 16:9, 1280x720.",
            (f"Attach {style_ref} (a picture from this video) as the exact visual-style reference" + ("; " + "; ".join(attach) if attach else "") + ".") if style_ref or attach else "",
            CARTOON_LOCK,
            "Premium cinematic cartoon science illustration: rich clean detail, dramatic lighting, deep contrast, strong depth, clean and intelligent. NO cartoon mascot, NO host character, NO person that is only there to react.",
            f"Video: \"{script.get('title', '')}\".",
            f"Scene: {concept.scene}. Show only the subject of the story, with a clear {design['emotion']} mood.",
            f"Environment: {concept.background or script.get('setting') or 'the authentic world of the story'}, with foreground, midground and background.",
            f"Composition: {SIDE_WORDS.get(design['layout'], SIDE_WORDS['subject_right'])}; one instantly readable focal idea, strong silhouette and phone-size clarity.",
            headline_instruction(concept, design["emotion"], "bold white lettering with a dark shadow and one accent colour on the key word"),
            THUMB_ANATOMY,
            "Do not create a collage, UI, logo or watermark.",
        ]
        if looks:
            parts.append("Keep these story references accurate: " + "; ".join(looks) + ".")
        return "\n".join(part for part in parts if part)
    parts = [
        "Create one finished YouTube thumbnail in 16:9, 1280x720.",
        f"Use the attached channel_direction_1920x1080.png as the exact visual-style reference and attach {bink_pose} as Bink's identity-and-pose reference"
        + ("; " + "; ".join(attach) if attach else "") + ".",
        CARTOON_LOCK,
        "Match the reference's premium cinematic 2D editorial-cartoon look: crisp deep-navy outlines, clean rounded shapes, flat colours with one subtle cel-shadow tone, warm golden story lighting, strong depth, polished detail and an intelligent all-ages Hindi-explainer mood.",
        "LOCK BINK: young Indian storyteller, warm medium-brown skin, large dark-brown eyes, thick black eyebrows, three-shape black hair quiff, burnt-orange rolled-sleeve overshirt, warm-cream T-shirt with one small orange diamond spark, deep-navy tapered trousers, cream sneakers with orange heel tabs. Never redesign his face, hair, emblem, outfit or proportions.",
        "Palette: burnt orange #F36B21, deep navy #172033, warm cream #FFF4DF, warm brown skin #B96F4A and muted teal #2A959C, with warm amber highlights.",
        f"Video: \"{script.get('title', '')}\".",
        f"Scene: {concept.scene}. Show Bink naturally participating with a clear {design['emotion']} expression and a readable gesture suited to this scene.",
        f"Environment: {concept.background or script.get('setting') or 'the authentic world of the story'}, simplified into a cinematic story vignette with foreground, midground and background.",
        f"Composition: {SIDE_WORDS.get(design['layout'], SIDE_WORDS['subject_right'])}; one instantly readable focal idea, strong silhouette and phone-size clarity.",
        headline_instruction(concept, design["emotion"], "bold warm-cream editorial lettering with a deep-navy shadow and one burnt-orange emphasis on the key word"),
        THUMB_ANATOMY,
        "Do not create a presentation board, character sheet, collage, UI, photorealistic image, 3D render, preschool style, logo or watermark. No duplicated characters.",
    ]
    if looks:
        parts.append("Keep these story references accurate: " + "; ".join(looks) + ".")
    return " ".join(part for part in parts if part)


def packaging_gate(meta: "LongMetadata", script: dict, system: str, request: str, providers: Providers) -> "LongMetadata":
    """Titles and thumbnail words that fail the packaging rules are written again ONCE with the reasons; what still fails is kept in `meta.packaging_notes` (nothing is dropped, the kit is never empty)."""
    found = packaging_check.audit(meta.titles, [c.text for c in meta.thumbnails], script)
    if found["titles"] or found["thumbnails"]:
        again = request + ("\n\nIMPORTANT: these were rejected by the packaging rules, write them again (all 5 titles and all 3 thumbnails, keep what was fine):\n"
                           + packaging_check.feedback(meta.titles, [c.text for c in meta.thumbnails], found)
                           + "\nEvery title and headline needs a NUMBER or two words of this video's own subject, no pointing word at the start, titles at most 70 characters.")
        try:
            retry = LongMetadata.model_validate_json(ask_json(providers, system, again, LongMetadata.model_json_schema()))
            subject = packaging_check.subject_words(script)
            for index in found["titles"]:  # a failing title is replaced by a passing new one (one that is not used yet)
                spare = next((t for t in map(clean, retry.titles) if t and t not in meta.titles and not packaging_check.title_problems(t, script, subject) and not TITLE_CLICHE.search(t)), None)
                if spare:
                    meta.titles[index] = spare
            for index in found["thumbnails"]:
                spare = next((c for c in retry.thumbnails if clean(c.text or c.big) and not packaging_check.thumbnail_problems(clean(c.text or f"{c.big} {c.small}"), script, subject)
                              and not CLICHE.search(c.text or c.big)), None)
                if spare and index < len(meta.thumbnails):
                    old = meta.thumbnails[index]
                    big, small = clean(spare.big), clean(spare.small)
                    meta.thumbnails[index] = old.model_copy(update={"text": clean(spare.text) or f"{big} {small}".strip(), "big": big, "small": small, "why": clean(spare.why) or old.why})
        except Exception:  # the first answers stay; the notes below say what is weak
            pass
        meta.thumbnail_text = meta.thumbnails[0].text
        found = packaging_check.audit(meta.titles, [c.text for c in meta.thumbnails], script)
    meta.packaging_notes = packaging_check.notes(found, meta.titles, [c.text for c in meta.thumbnails])
    return meta


def render_text(meta: LongMetadata) -> str:
    """Everything as one plain text file for pasting into YouTube Studio."""
    titles = "\n".join(f"{index}. {title}" + (f"   ({meta.title_notes[index - 1]})" if index <= len(meta.title_notes) else "") for index, title in enumerate(meta.titles, start=1))
    shorts = "\n".join(f"- {idea}" for idea in meta.shorts_ideas)
    thumbs = "\n".join(f"{index}. {item.text}   ({item.why})" for index, item in enumerate(meta.thumbnails, start=1))
    return (
        f"TITLE OPTIONS\n{titles}\n\nDESCRIPTION\n{meta.description}\n\nHASHTAGS\n{' '.join(meta.hashtags)}\n\nTAGS (paste into the Tags box)\n{', '.join(meta.tags)}\n\n"
        + (("PACKAGING CHECK (what the rules still dislike - fix before uploading)\n" + "\n".join(f"- {item}" for item in meta.packaging_notes) + "\n\n") if meta.packaging_notes else "") +
        f"PINNED COMMENT\n{meta.pinned_comment}\n\nTHUMBNAIL TEXTS\n{thumbs}\n\nBEST UPLOAD TIME\n{meta.upload_time}\nCATEGORY: {meta.category}\n\n"
        f"SHORTS TO CUT FROM THIS VIDEO\n{shorts}\n\nSTRATEGY\n{meta.strategy}\n"
        + (("\nEXTERNAL-AI THUMBNAIL PROMPTS (attach both reference images, paste one prompt into your image AI, then upload the result in YouTube Studio)\n" + "\n\n".join(f"{i}. {p}" for i, p in enumerate(meta.thumbnail_prompts, start=1)) + "\n") if meta.thumbnail_prompts else "")
    )


# ---------------------------------------------------------------- thumbnails
def is_mature(script: dict) -> bool:
    """Videos about attraction / desire get the dark, grown-up thumbnail look (still ad-safe)."""
    return bool(MATURE_TOPIC.search(f"{script.get('title', '')} {script.get('title_hindi', '')} {script.get('hook', '')}"))


def thumbnail_prompt(concept: ThumbConcept, setting: str, look: str, variant: int = 0, noir: bool = False, index: int = 0, people: str = "") -> str:
    scene = safe_scene(concept.scene, "The character")
    design = design_of(concept, index, variant)
    place = f" The place and moment: {concept.background}." if concept.background and not BANNED.search(concept.background) else ""
    feeling = f" The feeling it must trigger: {design['emotion']} - {EMOTIONS[design['emotion']]}."
    layout = " " + LAYOUTS[design["layout"]]
    if noir:  # the dark, grown-up look keeps its own world
        return f"{NOIR_STYLE}{layout} The idea: {scene}. The world: {setting}.{VARIANTS[variant % len(VARIANTS)] if variant else ''}"
    return f"{THUMB_STYLE}{feeling}{place}{layout} The idea: {scene}.{(' ' + people) if people else ''}{VARIANTS[(variant % len(VARIANTS)) if variant else 0]}"


def text_lines(text: str, across: bool = False) -> list[str]:
    """The words as lines. Beside the subject (left or right) they stack on two lines so they can be big; above or below it they run on one line when they fit."""
    words = [word for word in text.split() if any(char.isalnum() for char in word)][:4]  # a lone "/" or "-" is not a word
    if len(words) <= 1 or (across and len(" ".join(words)) <= 24):
        return [" ".join(words)]
    split = min(range(1, len(words)), key=lambda i: max(len(" ".join(words[:i])), len(" ".join(words[i:]))))
    return [" ".join(words[:split]), " ".join(words[split:])]


def text_side(raw: Path, layout: str) -> tuple[str, bool]:
    """(side of the words, flip the picture?). The words go on the darker part of the picture: when the model drew the dark area on the wrong side, the picture is mirrored (it has no text in it) or the words move to the darker band."""
    side = {"subject_right": "left", "subject_left": "right", "subject_center_text_top": "top", "subject_center_text_bottom": "bottom"}[layout]
    config = get_config()
    try:
        data = subprocess.run([config.ffmpeg_executable, "-loglevel", "error", "-i", str(raw), "-frames:v", "1", "-vf", "scale=48:27,format=gray", "-f", "rawvideo", "-"], capture_output=True, timeout=60, check=False).stdout
        if len(data) < 48 * 27:
            return side, False
        pixels = [[data[row * 48 + col] for col in range(48)] for row in range(27)]
        mean = lambda rows, cols: sum(pixels[r][c] for r in rows for c in cols) / (len(rows) * len(cols))  # noqa: E731
        left, right, top, bottom = mean(range(27), range(16)), mean(range(27), range(32, 48)), mean(range(9), range(48)), mean(range(18, 27), range(48))
    except (OSError, subprocess.SubprocessError, IndexError):
        return side, False
    if side == "left" and left > right + 10:
        return "left", True
    if side == "right" and right > left + 10:
        return "right", True
    if side == "top" and top > bottom + 25:
        return "bottom", False
    if side == "bottom" and bottom > top + 25:
        return "top", False
    return side, False


def thumbnail_ass(text: str, design: dict | None = None, side: str = "left") -> str:
    """Big, outlined lettering in a display font: a soft dark halo under the words, the words themselves with a thick outline, and the key line in the accent colour. The words sit on `side`."""
    design = design or {"font": "bold", "accent": "yellow"}
    devanagari = bool(DEVANAGARI.search(text))
    mood = design.get("font", "bold")
    family = HINDI_FONTS.get(mood, "Poppins Black") if devanagari else FONTS.get(mood, "Poppins ExtraBold")
    style = design.get("style", "outline") if design.get("style") in STYLES else "outline"
    across = side in ("top", "bottom")
    lines = text_lines(text if devanagari else text.upper(), across)
    longest = max((len(line) for line in lines), default=1)
    width = HINDI_WIDTH.get(family, 0.45) if devanagari else FONT_WIDTH.get(family, 0.7)  # a Devanagari letter is narrower than its code points suggest
    fits = (1150 if across else 570) / (width * max(longest, 1))  # the size at which the longest line just fits
    size = int(max(70, min(125 if across else 185, fits)))
    if style != "outline" or not devanagari and FONT_WIDTH.get(family, 0.7) > 0.6:  # a wide display font: keep the letters big and make them a little narrower instead
        size = int(max(size, min(125 if across else 150, 105 if across else 120)))
    squeeze = max(70, min(100, round(100 * fits / size)))  # the share of the normal letter width that still fits
    alignment, margin_l, margin_r, margin_v = {"left": (4, 52, 40, 0), "right": (6, 40, 52, 0), "top": (8, 40, 40, 34), "bottom": (2, 40, 40, 40)}[side]
    accent = ACCENTS.get(design.get("accent", "yellow"), ACCENTS["yellow"])
    marked = next((i for i, line in enumerate(lines) if any(char.isdigit() for char in line)), len(lines) - 1)  # the line with the number is the key line; otherwise the last one
    tilt = r"{\frz4}" if style == "tilt" else ""
    events: list[str] = []
    if style == "box":  # the key line sits in a bright box (black letters), the other lines are white with a thick outline: the magazine / big-channel look
        hidden = r"{\alpha&HFF&}"  # a line that keeps its place but is not drawn in this layer (every line sets its own look, so nothing spills onto the next line)
        halo_tags = r"{\alpha&H00&\bord18\blur7\1c&H000000&\3c&H000000&\1a&H30&\3a&H40&}"
        halo = [(hidden if i == marked else halo_tags) + line for i, line in enumerate(lines)]
        plain = [(hidden if i == marked else r"{\alpha&H00&}") + line for i, line in enumerate(lines)]
        boxed = [(r"{\alpha&H00&}" if i == marked else hidden) + line for i, line in enumerate(lines)]
        events.append("Dialogue: 0,0:00:00.00,0:00:05.00,T,,0,0,0,," + r"\N".join(halo))
        events.append("Dialogue: 1,0:00:00.00,0:00:05.00,T,,0,0,0,," + r"\N".join(plain))
        events.append("Dialogue: 2,0:00:00.00,0:00:05.00,B,,0,0,0,," + r"\N".join(boxed))
    else:
        body = r"\N".join((r"{\c" + accent + "}" + line) if i == marked and len(lines) > 1 else line for i, line in enumerate(lines))
        if style == "glow":  # a soft glow in the accent colour behind the words
            halo = r"{\bord22\blur16\1c" + accent + r"\3c" + accent + r"\1a&H60&\3a&H50&}" + r"\N".join(lines)
        else:
            halo = r"{\bord18\blur7\1c&H000000&\3c&H000000&\1a&H30&\3a&H40&}" + r"\N".join(lines)  # the dark halo under the words has no accent colour
        events.append(f"Dialogue: 0,0:00:00.00,0:00:05.00,T,,0,0,0,,{tilt}{halo}")
        events.append(f"Dialogue: 1,0:00:00.00,0:00:05.00,T,,0,0,0,,{tilt}{body}")
    outline = max(6, size // 16)
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1280", "PlayResY: 720", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: T,{family},{size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,{squeeze},100,0,0,1,{outline},{6 if style == 'outline' else 4},{alignment},{margin_l},{margin_r},{margin_v},1",
        f"Style: B,{family},{size},&H00000000,&H000000FF,{accent.rstrip('&')},{accent.rstrip('&')},0,0,0,0,{squeeze},100,0,0,3,{max(10, size // 9)},0,{alignment},{margin_l},{margin_r},{margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events,
    ])


def text_shade(side: str) -> str:
    """The picture gets darker on the side of the words (softly), so big lettering stays readable on a detailed picture."""
    amount = {"left": "X/(W*0.55)", "right": "(W-X)/(W*0.55)", "top": "Y/(H*0.5)", "bottom": "(H-Y)/(H*0.5)"}[side]
    floor = 0.5 if side in ("left", "right") else 0.55
    return f"geq=lum='lum(X,Y)*({floor}+{1 - floor}*min(1,{amount}))':cb='cb(X,Y)':cr='cr(X,Y)'"


def compose_thumbnail(raw: Path, text: str, destination: Path, design: dict | None = None, noir: bool = False) -> None:
    """Scale the picture to 1280x720, give it a little punch, darken the side of the words, burn the words in and save a JPEG under YouTube's 2 MB limit."""
    config = get_config()
    design = design or {"layout": "subject_right", "font": "bold", "accent": "yellow"}
    side, flip = text_side(raw, design.get("layout", "subject_right"))
    ass = destination.with_suffix(".ass")
    ass.write_text(thumbnail_ass(text, design, side), encoding="utf-8-sig")
    fonts = Path(config.thumbnail_fonts_dir) if Path(config.thumbnail_fonts_dir).is_dir() else Path(config.fonts_dir)
    escape = lambda path: path.as_posix().replace(":", r"\:").replace("'", r"\'")  # noqa: E731
    grade = "eq=contrast=1.12:saturation=0.95" if noir else "eq=contrast=1.08:saturation=1.22,vignette=PI/5"  # punchier colour and a soft vignette pull the eye to the subject
    chain = f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,{'hflip,' if flip else ''}format=yuv420p,{grade},unsharp=5:5:0.6,{text_shade(side)},ass='{escape(ass)}':fontsdir='{escape(fonts)}'"
    try:
        for quality in (2, 4, 6, 9, 14):
            result = subprocess.run([config.ffmpeg_executable, "-y", "-loglevel", "error", "-i", str(raw), "-vf", chain, "-frames:v", "1", "-q:v", str(quality), str(destination)], capture_output=True, text=True, timeout=120, check=False)
            if result.returncode != 0:
                raise RuntimeError(f"Thumbnail text failed: {result.stderr[-300:]}")
            if destination.stat().st_size <= 1_900_000:
                return
    finally:
        ass.unlink(missing_ok=True)
