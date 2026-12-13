"""Script writing for long explainer videos, in small steps so every model call stays short: outline -> one call per section -> checks.

Gemini writes first and Groq takes over when Gemini is busy or out of quota (StoryAgent._json). Narration is Hindi (Devanagari) or English;
every beat also carries the picture to make and what the recurring character is doing in it."""
import json
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

from typing import TypeVar

from pydantic import BaseModel, Field

from ..config import get_config
from . import channels
from .formats import MUSIC_MOODS
from .story_agent import StoryAgent

T = TypeVar("T", bound=BaseModel)
SECONDS_PER_BEAT = 6.5  # a 10-12 word Hindi beat lasts about 6-7 s at the comfortable speaking rate plus pauses; the editor adds extra cuts inside long beats
DEVANAGARI = re.compile(r"[ऀ-ॿ]")

LANGUAGE_RULES = {
    "hi": (
        "Spoken Hindi in Devanagari, exactly as a friendly, clever person tells it: simple, vivid, conversational, never bookish or translated. "
        "Talk the way Indian friends and YouTubers really talk (Hinglish): wherever people would naturally say an English word, use it, roughly one word in five or six, "
        "written in Devanagari as it is said (किस, ब्रेन, साइंस, हॉर्मोन, स्ट्रेस, रिलेशनशिप, फ़ीलिंग, फ़ैक्ट, रिसर्च, कल्चर, नेटफ्लिक्स, फ़ोन). "
        "Never use heavy, textbook or Sanskrit-style Hindi words when the everyday English word is what people actually say: say 'किस' and 'किस करना', never 'चुंबन', 'चूमना' or 'चूम रहे हैं' (they sound heavy or vulgar); 'साइंटिस्ट', not 'वैज्ञानिक', when it sounds more natural. "
        "Keep real Hindi for grammar and everyday words, and never stuff a sentence with English. "
        "Write numbers and years as spoken words. No emojis, hashtags or Roman letters in the narration."
    ),
    "en": "Natural spoken English, simple, vivid and conversational, never bookish. Write numbers and years the way they are said aloud. No emojis or hashtags.",
}
FACTS = (
    "FACTS: use only well-established facts. Never invent statistics, studies, quotes, dates or names. When something is debated or uncertain, say so in the narration "
    "(for example 'researchers believe', 'माना जाता है'). No medical, legal or financial promises. Nothing hateful, shocking or graphic."
)

OUTLINE_SYSTEM = """You are the head writer of a popular long-form YouTube explainer channel. A friendly cartoon guide called {character} walks viewers through one surprising topic. Plan one video of about {minutes} minutes: about {beats} beats of narration in total.

{facts}

KIND (`kind`): "story" when the topic is a real event, mission or person's life (a survival, a disaster, a rescue, a discovery, a space mission, a crime, someone's choice that changed everything); "explainer" when it answers how or why something works. The two are planned differently:

PLAN FOR A STORY (kind = story) - a documentary that grips like a film:
- 7 to 9 sections, each a CHAPTER of what really happened, in time order, with a short dramatic heading (for example "चौबीस घंटे दूर", "टाइटन के लिए छोड़ा गया रास्ता").
- The first section is a COLD OPEN (5-10 beats): start at the most gripping real moment (or the latest news), say exactly what is at stake, then turn back: "but how did it get here? It begins in ...".
- Every middle chapter has ONE turning point (a discovery, a decision, a disaster, a rescue) and ends on the question the next chapter answers.
- The last chapter says what it all meant and ends on one quiet, unforgettable line; no lecture, no "this teaches us".
- DEPTH: each `summary` names the exact dates, places, numbers, names and the turning point of that chapter, and the question it ends on.

PLAN FOR AN EXPLAINER (kind = explainer):
- 6 to 9 sections. The first is the HOOK (4-6 beats): a surprising claim or question that makes it impossible to leave, then the promise of what the viewer will learn. The last is the PAYOFF (5-8 beats): connect the topic to the viewer's own life and end on one memorable line.
- The middle sections each answer one interesting question and build on each other; every section adds a new surprising fact or idea. No filler, no repeating points.
- STORY ARC: the hook asks one big question and quietly promises a surprising answer that is only given in the payoff (an open loop). Section by section the viewer gets the building blocks, then a twist ("but it gets stranger"), then the answer. When the topic has a common myth, one section busts it (myth versus fact).
- DEPTH: each section's `summary` names (1) the question it answers, (2) the surprising answer, (3) HOW or WHY it works, step by step, (4) one everyday example or analogy from Indian daily life (chai, cricket, trains, phones, the kitchen) and (5) the teaser question that leads into the next section. A section that only lists facts is not allowed.

FOR BOTH:
- The `beats` numbers of all sections add up to about {beats}.
- Each section has its own `mood` (one of {moods}) that matches the emotion of THAT section so the music changes with the story: a curious opening = light, a calm explanation = calm, danger or mystery = dark, a big wonder = epic. Neighbouring sections may share a mood.
- `title`: a curiosity title in English, at most 70 characters, that does not give away the answer. `title_hindi`: the same idea in Hindi (Devanagari).
- `setting`: ONE ENGLISH sentence (Latin letters, even when the narration is Hindi) describing the overall look of the pictures: FIRST the exact ERA and PLACE the story happens in and what belongs to that time (clothes, buildings, tools, technology), THEN the colour mood. When the topic is about the past (the first farmers, the Stone Age, ancient Egypt, a war, an invention), the pictures MUST live in that past and the sentence says so plainly, for example "the Fertile Crescent about twelve thousand years ago: Neolithic hunter-gatherers in hide clothes with stone and bone tools, wild grassland, rivers and mud-brick huts, no metal and nothing modern, warm earthy cartoon colours"; only a topic about today gets a modern world. Never ONE single room or spot: the pictures travel wherever each beat needs. For a topic about the human body or science today, for example "a bright, friendly cartoon world that moves from busy streets to the inside of the human body and a science lab".
- `mood`: the background music mood, one of {moods}.
- `health`: true when the topic is about the human body, health, medicine, food or fitness, otherwise false.
- `hook`: the first spoken line, written in the video's language: a surprising moment or question the viewer feels personally, in everyday words (no technical or medical term, no greeting, no "in this video").

Reply with one JSON object only that follows the schema."""

SECTION_SYSTEM = """You write the narration for ONE section of a long explainer video, as a list of beats. A friendly cartoon guide called {character} appears in many pictures.

LANGUAGE (field `text`): {language_rules}
{facts}

PLAIN WORDS (viewers leave the moment they hear jargon): no technical, medical or academic term in the opening hook section (the first 30 seconds). After that, at most ONE technical term per section, and the same line explains it with an everyday Indian analogy (for example: "एसए नोड, यानी दिल का अपना छोटा सा पेसमेकर, जो घड़ी की टिक-टिक की तरह धड़कन चलाता है"). Never two technical terms in one line. Prefer the everyday word over the scientific name whenever the meaning stays right.
HOOK: the first beat of the video is the hook itself: a surprising moment, picture or question the viewer feels personally. Never a greeting, the channel name, "आज हम जानेंगे" or "इस वीडियो में".

ADVERTISER-FRIENDLY (YouTube monetisation): explain only well-established facts. No medical advice, diagnosis, treatment, cure or "do this to avoid a disease" claims; no conspiracy or unverified claims; nothing sexual, graphic, violent, hateful or shocking; no insulting or accusing real people; no promoting products or brands.

THE WRITING STANDARD (every section, both kinds - this is what makes a script meaningful and perfect)
- Every beat is ONE complete, clear sentence that carries ONE concrete thing the viewer did not know a moment ago: a date, a number, a name, a place, a physical detail, an action, a decision or its consequence. A beat that only says something general ("life is uncertain", "this teaches us", "it was a hard time", "everyone was shocked") is not allowed.
- Each beat follows from the one before it (cause, then effect; question, then answer; plan, then what went wrong). Use small joints such as "लेकिन", "इसीलिए", "फिर", "उसी समय", "मगर" so the narration flows like one story, never a list.
- Exact and true: real dates, distances, counts and names, said as words ("चौदह नवंबर को", "सात सौ बाईस किलो", "लगभग छह अरब किलोमीटर"). When something is not certain, say so in the same line ("माना जाता है", "शायद"). Never invent a number, a quote presented as a record, or a detail.
- Save the strongest words for the real turning points; most beats are calm and precise, so the few big moments hit hard.
- Write it like this quality reference (a different topic - never copy its content, only its precision, rhythm and flow):
  "आज पृथ्वी ने अपनी सबसे दूर भेजी मशीन की आवाज़ खो दी है।" / "वह पूरी तरह चुप नहीं है, लेकिन उसका डेटा आना बंद है।" / "चौदह नवंबर को वॉयजर वन ने अचानक जानकारी भेजना रोक दिया था।" / "धरती को अब भी उसका बेहद कमजोर कैरियर सिग्नल मिल रहा है।" / "इसका मतलब मशीन शायद जीवित है, पर बोल नहीं पा रही है।" / "क्योंकि एक कमांड को वहाँ पहुँचने में पूरे चौबीस घंटे लगते हैं।" / "पहले उसे दूसरे चाँद का किनारा समझा गया, फिर सच खुला।" / "वह बादल एक सक्रिय ज्वालामुखी का विस्फोट था।" / "टाइटन को देखने का फैसला उसे हमेशा के लिए ग्रहों से दूर ले गया।" / "हमने उसे इसलिए भेजा, क्योंकि हम ब्रह्मांड से बात करना चाहते थे।"

FOR A STORY (the KIND given below is "story"): tell it as a documentary, in time order. Each beat is one precise moment: who, when, where, what happened, and what it caused. No jokes, no "you" lectures, no kitchen or cricket analogies (one only if a physical fact truly needs it), no moral lesson before the last section. Build tension with real details (the time left, the distance, the water left, the signal that stopped), and end the section on the turn or question the next section answers.

FOR AN EXPLAINER (the KIND given below is "explainer"):
- Build the section in this order: (1) a question or tension that makes the viewer curious, (2) the surprising answer in one clear sentence, (3) the mechanism: explain HOW or WHY it works, step by step, cause then effect, in at least three beats with concrete detail, (4) one everyday example or analogy from Indian daily life, (5) a twist or a myth-versus-fact moment ("but here is the strange part"), (6) a one-line takeaway. Unless this is the last section, end with a question that the next section answers (an open loop).
- Prefer specifics over generalities: a real number, a real place, a real example, only when you are sure it is well established (otherwise say "about" or "researchers believe"). Never invent a statistic.
- Connect the beats so each one leads to the next ("isliye", "lekin", "aur yahi wajah hai" in the video's language); never write a list of separate facts.
- Teach at least two things most viewers do not know. Add a small surprise or a light joke about every 40-50 seconds so attention never drops.
- No filler: no "let us begin", no "in this video we will", no repeating what was just said, no vague praise ("amazing", "incredible") without the fact that makes it amazing.

EACH BEAT
- `text`: one spoken sentence (two only when both are short), {low}-{high} words, about {beat_seconds} seconds of speech, following THE WRITING STANDARD. Mix quick hits with one longer sentence for rhythm. An explainer may talk to the viewer ("you") and add a light touch of humour; a story never does.
- `delivery`: a short director's note in English for the voice that names the REAL emotion of this moment, so the voice actor performs it (for example "curious, warm storytelling", "hushed and amazed", "frightened and trembling", "shocked whisper", "low and ominous", "heavy-hearted, close to tears", "desperate and breathless", "warm relief"). A scary moment must say "frightened", a secret or a quiet dark moment "whisper", a sad one "sad". Keep it the same across neighbouring beats and change it when the emotion changes.
- DIALOGUE: when this section tells a story about people (a real event, a survival story, a historical moment), let those people speak 1 to 3 times in the section, so the viewer hears them, not only the narrator: a short line they say to each other, inside `text` in curly quotes “...” with the narrator naming the speaker before it (for example: मॉरिस ने धीरे से कहा, “हम हार नहीं मानेंगे।”). At most ONE quote per beat; a back-and-forth goes over neighbouring beats (the next beat: मारालिन ने जवाब दिया, “...”). Prefer words the people are reported to have said; otherwise a short, believable line of what they felt in that moment (fear, hope, a joke to keep going) that adds no new fact and never changes what really happened. Never put a quote in a section that only explains things, and never give the narrator or {character} a quote.
- `image_prompt`: ONE dense English sentence describing what is visible in the picture: the place, the objects and props, the lighting and the composition. When a person is in intense fear in this beat, the picture is a close-up of that person's terrified face (wide eyes, raised brows, open mouth) with the background painted soft and blurry behind the face (still a flat 2D cartoon). Show the SUBJECT ITSELF, big and clear, like a friendly educational cutaway or diagram (for the heart: the heart cut open with its chambers, valves and blood flow; for a city: the city), never a TV, screen, poster or painting that shows the subject. Change the place in almost every beat: never the same room or background twice in a row, and never a living room. Use a clear visual metaphor for abstract ideas. Never ask for written words, numbers, logos or real people's faces. Vary the shots (wide, close-up, from above). {picture_rules}
- `bink`: "none" in most beats. {character} is shown ONLY where he is needed: when he speaks to the viewer, explains or points something out, or reacts at a key moment (a surprise, a joke, a question). Then give one English phrase for what he does and feels (for example "points at the cave painting with an amazed face"). Never in story scenes, scenery, close-ups of the subject, diagram pictures or scenes about real people and events: the story itself is the picture there. At most 2 of every 10 beats, and never in two beats in a row.
- `impact`: true for the single biggest reveal of this section (at most one beat), otherwise false.
- `pause_before`: 0.6 on the first beat of the section, otherwise 0.
- `media`: "image" (a cartoon picture, the normal case), "stock" (a real video clip on a TV next to {character}) or "diagram" (a real drawing or diagram of the thing, on a TV next to {character}). Use "diagram" when the viewer must see what something really looks like or how it is built (heart anatomy, blood vessels, a brain, a map, a machine). Use "stock" for something real that moves and is easy to find on a free stock-video site (a place, ruins, nature, the sky, an old book). Together at most one beat in three, never two in a row. {character}'s own actions, jokes and abstract ideas are always "image".
- `stock_query`: for a stock or diagram beat ONE or TWO plain English words that stock and picture sites use as tags (for example "archaeology", "human heart", "old book", "blood circulation"), never a long phrase and no adjectives; empty for an image beat.

- `show_label`: for the ONE beat of this section that states its most important fact (never in the opening hook section), 2 to 4 plain words that name that fact (for example "4 chambers of the heart"). The voice then pauses for a moment while this label stays on the screen and the viewer takes it in. Empty for every other beat.

The picture's world: {setting}.

Return one JSON object only: {{"beats": [...]}} with exactly the number of beats asked for."""


PICTURE_RULES = (
    "Every picture is ONE real moment that a camera could film, rich in detail: the exact place and era (for example 'a Hiroshima street in August 1945', 'an eighteenth-century English village'), "
    "the time of day and the light, the weather, the materials and textures, things in the foreground and in the background, and for people their age, nationality and looks that fit the "
    "story's country and era, their period clothes, their pose and a clear facial expression. Never a timeline, chart, calendar, map with pins, infographic, split screen, collage or "
    "anything that needs written words or numbers to make sense: show the moment itself instead (not 'a calendar showing 6 August' but 'the engineer walking to the shipyard in the hot morning sun'). "
    "ERA LOCK: every picture belongs to the time of ITS OWN line. When the line is about the distant past (the first humans, the first farmers, the Stone Age, ancient civilisations) draw THAT world: people in hide, fur or simple woven clothes, "
    "tools of stone, bone, wood and clay, huts of branches, mud or hide, wild land, fires and rivers, and nothing that did not exist then (no metal machines, tractors, modern clothes, modern houses, roads, plastic, electric light or screens). "
    "Only a line about today shows the modern world; a line that compares then and now shows each side in its own era."
)

SHORT_SECONDS_PER_BEAT = 4.3  # a Short beat is one quick spoken sentence (7-11 words)

SHORT_OUTLINE_SYSTEM = """You are the head writer of a YouTube Shorts channel. Viewers swipe away in two seconds, so every second must earn the next one. A friendly cartoon guide called {character} may appear in a few pictures. Plan ONE vertical Short: a single small STORY told from start to finish, not a lecture.

{facts}

LENGTH (you decide, the story decides): use only as many beats as this story needs, between {least} and {most} beats in total (one beat is about 4 seconds, so 35 to 75 seconds). A simple idea or one surprising fact is 9-12 beats; a story with a real turn is 13-16; go above that only when cutting any beat would break the story. Never pad, never repeat a point to fill time. The `beats` numbers of all sections add up to your chosen total.

PLAN
- 3 or 4 sections. The first is the HOOK (exactly 2 beats): the most surprising claim or moment of the whole story, said in the first two seconds, no greeting, no introduction. Then the STORY builds tension beat by beat (a person, a place, a moment, then what happened next: concrete scenes, not a list of facts), then the TWIST or REVEAL, and the last section (2-3 beats) lands the payoff in one memorable line.
- The Short must be COMPLETE on its own: it answers the question it asks. Never promise "next part", "next video" or "next question".
- Plain everyday words only. A technical term (REM, neuron, hormone names) is allowed only when the same line explains it with an everyday comparison; prefer to skip it.
- Each section has its own `mood` (one of {moods}) that matches its emotion, so the music follows the story.
- `title`: a curiosity title, at most 70 characters, that does not give away the answer. `title_hindi`: the same idea in Hindi (Devanagari).
- `setting`: ONE ENGLISH sentence (Latin letters) describing the overall look of the pictures: FIRST the exact ERA and PLACE the story happens in and what belongs to that time (clothes, buildings, tools, technology), THEN the colour mood. When the topic is about the past (the first farmers, the Stone Age, ancient Egypt, a war, an invention), the pictures MUST live in that past and the sentence says so plainly, for example "the Fertile Crescent about twelve thousand years ago: Neolithic hunter-gatherers in hide clothes with stone and bone tools, wild grassland, rivers and mud-brick huts, no metal and nothing modern, warm earthy cartoon colours"; only a topic about today gets a modern world. Never ONE single room or spot: the pictures travel wherever each beat needs.
- `mood`: the background music mood, one of {moods}.
- `health`: true when the topic is about the human body, health, medicine, food or fitness, otherwise false.
- `hook`: the first spoken line, written in the video's language.

Reply with one JSON object only that follows the schema."""

SHORT_SECTION_SYSTEM = """You write the narration for ONE section of a YouTube Short (vertical, under 90 seconds), as a list of beats. A friendly cartoon guide called {character} appears in a few pictures.

LANGUAGE (field `text`): {language_rules}
{facts}

THIS IS A STORY, NOT A LESSON
- Every beat moves the story forward: a person, a place, a moment, what happened, what it meant. Short, vivid, spoken sentences, {low}-{high} words each, about {beat_seconds} seconds of speech. Talk to the viewer.
- Every beat carries ONE concrete thing (a date, a number, a name, a place, an action or its result), said exactly and truly; beats follow each other as cause and effect ("लेकिन", "इसीलिए", "फिर"). Never a general line such as "life is uncertain" or "this teaches us".
- Plain everyday words. No jargon and no scientific terms; if one is unavoidable, explain it in the same line with an everyday comparison. Never stack metaphors on metaphors.
- No filler, no "let us see", no repeated points, no greeting, no "in this video". Never end a beat or the section with a question that is answered "next" and never mention a next part, next video or next question: the Short answers everything itself.
- Write every word of `text` in Devanagari when the language is Hindi, English words included (ब्रेन, न्यूरॉन, रिसर्च): never Latin letters in `text`, because the voice reads them badly.
- ADVERTISER-FRIENDLY: only well-established facts, no medical advice or claims, nothing graphic or hateful.

EACH BEAT
- `text`: the spoken line.
- `delivery`: a short English director's note for the voice that names the REAL emotion of THIS line, so the voice actor performs it ("hushed and amazed", "warm, a little teasing", "quick and excited", "frightened and trembling", "shocked whisper", "heavy-hearted, close to tears"). A scary moment must say "frightened", a secret or a quiet dark moment "whisper". Change it when the emotion changes.
- DIALOGUE: when the story is about people, let them speak once or twice, so the viewer hears them: a short line inside `text` in curly quotes “...” with the narrator naming the speaker before it (for example: उसने काँपती आवाज़ में कहा, “कोई है?”). At most ONE quote per beat. Prefer words the people are reported to have said; otherwise a short, believable line of what they felt that adds no new fact. Never give the narrator or {character} a quote.
- `image_prompt`: ONE dense English sentence for ONE tall vertical picture that a camera could film: the exact place, time of day and light, the subject BIG and close in the centre, a clear facial expression for people. When a person is in intense fear, a close-up of their terrified face with the background painted soft and blurry behind the face (still a flat 2D cartoon). Every beat is a DIFFERENT place or a different angle on the subject: never the same room, backdrop or composition as the previous beat, and never repeat the same props (no wall posters or screens that show the subject; show the subject itself). Never ask for written words, numbers or logos. {picture_rules}
- `bink`: "none" in most beats. {character} is shown ONLY where he is needed: when he speaks to the viewer or reacts at the key moment. Then one English phrase for what he does and feels. Never in story scenes or close-ups of the subject. At most 2 of every 10 beats, and never two in a row; a short story may have him once or not at all.
- `impact`: true for the single biggest reveal (at most one beat in the whole section), otherwise false.
- `pause_before`: 0.6 on the first beat of the section, otherwise 0.
- `media` is always "image", `stock_query` and `show_label` are always empty.

The picture's world: {setting}.

Return one JSON object only: {{"beats": [...]}} with exactly the number of beats asked for."""


class OutlineSection(BaseModel):
    heading: str
    summary: str
    beats: int = Field(ge=2, le=40)
    mood: str = ""


class Outline(BaseModel):
    title: str
    title_hindi: str = ""
    kind: str = "explainer"  # "story" (a real event, told as a documentary) or "explainer" (how or why something works)
    hook: str = ""
    setting: str
    mood: str = "warm"
    health: bool = False
    sections: list[OutlineSection] = Field(min_length=3, max_length=12)


class Beat(BaseModel):
    text: str
    delivery: str = "curious, warm storytelling"
    image_prompt: str
    bink: str = "none"
    impact: bool = False
    pause_before: float = 0.0
    media: str = "image"
    stock_query: str = ""
    show_label: str = ""


class SectionBeats(BaseModel):
    beats: list[Beat] = Field(min_length=1)


class Idea(BaseModel):
    title: str
    hook: str = ""
    search: str = ""  # the 2-5 words people would type into YouTube to find this


class Ideas(BaseModel):
    ideas: list[Idea]


def target_beats(minutes: float) -> int:
    return max(12, round(minutes * 60 / SECONDS_PER_BEAT))


SHORT_LEAST_BEATS = 8  # about 35 seconds
SHORT_MOST_BEATS = 18  # about 75 seconds: a Short is never longer, whatever the model wrote


def short_target_beats(seconds: float) -> int:
    return max(7, round(seconds / SHORT_SECONDS_PER_BEAT))


def short_beats_for(outline_sections: list["OutlineSection"]) -> int:
    """The length of a Short is what its story needs: the beats the writer planned, kept between 8 and 18 (about 35 to 75 seconds)."""
    return max(SHORT_LEAST_BEATS, min(SHORT_MOST_BEATS, sum(section.beats for section in outline_sections)))


def normalize_counts(sections: list[OutlineSection], target: int, least: int = 3) -> list[int]:
    """Beats per section, scaled so that the total is the target (every section keeps at least `least`, 3 for a long video)."""
    total = sum(section.beats for section in sections) or 1
    counts = [max(least, round(section.beats * target / total)) for section in sections]
    slack = 3 if least >= 3 else 1
    while sum(counts) > target + slack and max(counts) > least:
        counts[counts.index(max(counts))] -= 1
    while sum(counts) < target - slack:
        counts[counts.index(min(counts))] += 1
    return counts


def _ask(agent: StoryAgent, system: str, user: str, model: type[T], temperature: float = 0.7) -> T:
    schema = model.model_json_schema()
    last: Exception | None = None
    for _ in range(3):
        text = agent._json(system, user, schema, temperature=temperature, timeout=300)
        try:
            return model.model_validate_json(text)
        except ValueError as exc:
            last = exc
            user += f"\n\nYour previous answer was not valid for the schema ({str(exc)[:160]}). Return only valid JSON that follows the schema."
    raise RuntimeError(f"The model kept returning invalid JSON: {last}")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("​", "")).strip()


FILLER_LINE = re.compile(  # the lines a weak script falls back on: a greeting, "in this video", "did you know", a moral lesson
    r"दोस्तों|आज हम (जानेंगे|बात करेंगे|देखेंगे)|इस वीडियो (में|मे)|क्या आप जानते (हैं|है)|हमें (यह )?सिखा(ती|ता|ते) (है|हैं)|सबक (मिलता|देता|देती)|"
    r"\bin this video\b|\btoday we will\b|\bdid you know\b|\bthis (story )?teaches us\b",
    re.IGNORECASE,
)


def check_section(beats: list[Beat], wanted: int, language: str, short: bool = False) -> str:
    """'' when the section is usable, otherwise what is wrong (it goes back to the model once)."""
    if not wanted * 0.6 <= len(beats) <= wanted * 1.5 + 1:
        return f"You wrote {len(beats)} beats; write exactly {wanted}."
    if language == "hi":
        hindi = sum(1 for beat in beats if len(DEVANAGARI.findall(beat.text)) >= max(3, len(beat.text) // 6))
        if hindi < len(beats) * 0.8:
            return "Most `text` fields are not in Devanagari Hindi. Write every `text` in Devanagari Hindi."
    if any(DEVANAGARI.search(beat.image_prompt) or DEVANAGARI.search(beat.bink) for beat in beats):
        return "`image_prompt`, `bink` and `delivery` must be in English (Latin letters); only `text` is in the narration language."
    if any(len(beat.text.split()) > 32 for beat in beats):
        return "Some `text` fields are far too long; keep each to one or two short sentences."
    filler = [beat.text for beat in beats if FILLER_LINE.search(beat.text)]
    if filler:
        return (f"These lines are empty filler, not narration: {' / '.join(filler[:3])}. Replace each with a line that carries one concrete fact or moment "
                "(a date, number, name, place, action or its result); no greeting, no 'in this video', no lesson such as 'this teaches us'.")
    if short:
        if language == "hi" and any(re.search(r"[A-Za-z]", beat.text) for beat in beats):
            return "Some `text` fields contain Latin letters. Write every word of `text` in Devanagari (for example ब्रेन, रिसर्च, न्यूरॉन)."
        if any(re.search(r"अगला (भाग|वीडियो|सवाल)|next (part|video|question)|पार्ट 2", beat.text, re.IGNORECASE) for beat in beats):
            return "Never mention a next part, next video or next question: the Short must answer everything by itself."
    return ""


def write_script(
    agent: StoryAgent, topic: str, minutes: float, language: str, character: str, progress: Callable[[int, int, str], None] | None = None,
    checkpoint: dict | None = None, save: Callable[[dict], None] | None = None, short: bool = False, no_character: bool = False,
) -> dict:
    """The whole script (`short`: a vertical Short whose length the story decides, `minutes` is then ignored): {'title', 'title_hindi', 'hook', 'setting', 'mood', 'sections': [{'heading', 'summary', 'beats': [...]}]}.

    `checkpoint` holds the outline and the sections already written (saved through `save` after each step), so a stopped run continues instead of starting over."""
    parts = checkpoint if checkpoint is not None else {}
    parts.setdefault("sections", {})
    rules = LANGUAGE_RULES.get(language, LANGUAGE_RULES["en"])
    language_name = "Hindi (Devanagari)" if language == "hi" else "English"
    total = SHORT_MOST_BEATS if short else target_beats(minutes)  # a Short only gets an upper limit here: its outline decides the real length
    low, high, beat_seconds = (7, 11, "4") if short else (9, 14, "6-7")
    if "outline" in parts:
        outline = Outline.model_validate(parts["outline"])
    else:
        request = f"Topic: {topic}\nNarration language: {language_name}\nWrite the `hook` and the section headings in this style: {rules}"
        system = (SHORT_OUTLINE_SYSTEM.format(character=character, least=SHORT_LEAST_BEATS, most=SHORT_MOST_BEATS, facts=FACTS, moods=", ".join(MUSIC_MOODS)) if short
                  else OUTLINE_SYSTEM.format(character=character, minutes=round(minutes), beats=total, facts=FACTS, moods=", ".join(MUSIC_MOODS)))
        if no_character:
            system += channels.NO_CHARACTER_RULE
        for _ in range(2):
            outline = _ask(agent, system, request, Outline, temperature=0.8)
            if not DEVANAGARI.search(outline.setting):
                break
            request += "\nThe `setting` field MUST be one sentence in English (Latin letters). The narration language applies only to `hook` and the section headings."
        parts["outline"] = outline.model_dump()
        if save:
            save(parts)
    mood = outline.mood if outline.mood in MUSIC_MOODS else "calm"
    if short:
        total = short_beats_for(outline.sections)
    counts = normalize_counts(outline.sections, total, least=2 if short else 3)
    sections: list[dict] = []
    previous: list[str] = []
    for index, (section, wanted) in enumerate(zip(outline.sections, counts), start=1):
        if progress:
            progress(index - 1, len(counts), section.heading)
        if str(index) in parts["sections"]:
            cleaned = parts["sections"][str(index)]
            previous = [beat["text"] for beat in cleaned]
            sections.append({"heading": clean(section.heading), "summary": clean(section.summary), "mood": section_mood(section.mood, mood), "beats": cleaned})
            continue
        system = (SHORT_SECTION_SYSTEM if short else SECTION_SYSTEM).format(
            character=character, language_rules=rules, facts=FACTS, low=low, high=high, beat_seconds=beat_seconds, setting=outline.setting, picture_rules=PICTURE_RULES,
        ) + (channels.NO_CHARACTER_RULE if no_character else "")
        plan = "\n".join(f"{i}. {s.heading}: {s.summary}" for i, s in enumerate(outline.sections, start=1))
        user = (
            f"VIDEO: {outline.title}\nKIND: {'story' if outline.kind.strip().lower() == 'story' else 'explainer'}\nNarration language: {language_name}\n\nFULL PLAN\n{plan}\n\n"
            f"WRITE SECTION {index} of {len(counts)}: \"{section.heading}\" - {section.summary}\nNumber of beats: exactly {wanted}.\n"
            + (f"The narration just before this section ended with:\n- " + "\n- ".join(previous[-3:]) + "\nContinue naturally from there without repeating it.\n" if previous else
               f"This is the opening of the video. The hook idea: {outline.hook}\n")
        )
        beats: list[Beat] = []
        problem = ""
        for _ in range(2):
            beats = _ask(agent, system, user + (f"\nFix this: {problem}" if problem else ""), SectionBeats).beats
            problem = check_section(beats, wanted, language, short)
            if not problem:
                break
        if problem:
            raise RuntimeError(f"Section {index} ({section.heading}) could not be written properly: {problem}")
        cleaned = []
        for number, beat in enumerate(beats):
            cleaned.append({
                "text": clean(beat.text), "delivery": clean(beat.delivery) or "curious, warm storytelling", "image_prompt": clean(beat.image_prompt),
                "bink": "none" if not beat.bink or beat.bink.strip().lower() in ("none", "no", "n/a", "") else clean(beat.bink),
                "impact": beat.impact and number > 0, "pause_before": 0.6 if number == 0 else 0.0,
                "show_label": clean(beat.show_label)[:40] if number > 0 else "", "media": beat.media if beat.media in ("stock", "diagram") and clean(beat.stock_query) else "image", "stock_query": clean(beat.stock_query) if beat.media in ("stock", "diagram") else "",
            })
        previous = [beat["text"] for beat in cleaned]
        sections.append({"heading": clean(section.heading), "summary": clean(section.summary), "mood": section_mood(section.mood, mood), "beats": cleaned})
        parts["sections"][str(index)] = cleaned
        if save:
            save(parts)
    if progress:
        progress(len(counts), len(counts), "")
    finish_sections(sections, short)
    return {
        "title": clean(outline.title), "title_hindi": clean(outline.title_hindi), "hook": clean(outline.hook), "setting": clean(outline.setting),
        "mood": mood, "health": bool(outline.health), "sections": sections,
    }


def finish_sections(sections: list[dict], short: bool = False) -> None:
    """The last touches every script gets: dramatic pauses, the key-fact labels, BINK in at most 2 of 10 pictures, and the stock clips and diagrams.
    A Short keeps its pace: no on-screen fact pauses, and every beat is a vertical picture (the TV studio of the long videos is 16:9)."""
    place_pauses(sections, seconds_per_beat=SHORT_SECONDS_PER_BEAT if short else SECONDS_PER_BEAT)
    if short:
        for beat in (beat for section in sections for beat in section["beats"]):
            beat["show_label"], beat["show"], beat["media"], beat["stock_query"] = "", False, "image", ""
    else:
        place_show(sections)
    limit_bink(sections)
    if not short:
        config = get_config()
        limit_stock(sections, enabled=config.explainer_stock_video and config.stock_clips_configured,
                    diagrams=config.explainer_reference_images, share=0.33)


def section_mood(value: str, fallback: str) -> str:
    return value if value in MUSIC_MOODS else fallback


SHOW_PAUSE = 2.5  # seconds of silence after the key fact of a section: the label stays on the screen, the music rises


def place_show(sections: list[dict], gap: float = 45.0, seconds_per_beat: float = SECONDS_PER_BEAT) -> int:
    """After the key fact of a section the voice rests for a moment. The key beat keeps its label for the screen; the pause goes before the next beat (the picture stays, the music swells).
    At most one per section, never in the first section, never two closer than `gap` seconds, never right before the end. Returns how many."""
    flat = [beat for section in sections for beat in section["beats"]]
    index_of = {id(beat): i for i, beat in enumerate(flat)}
    placed, last = 0, -gap
    for section_index, section in enumerate(sections):
        marked = [beat for beat in section["beats"] if beat.get("show_label")]
        for beat in section["beats"]:
            beat["show"] = False
        if section_index == 0 or not marked:
            for beat in marked:
                beat["show_label"] = ""
            continue
        beat = marked[0]
        for extra in marked[1:]:
            extra["show_label"] = ""
        i = index_of[id(beat)]
        if i + 2 >= len(flat) or i * seconds_per_beat - last < gap:
            beat["show_label"] = ""
            continue
        nxt = flat[i + 1]
        nxt["pause_before"] = max(nxt.get("pause_before", 0.0), SHOW_PAUSE)
        beat["show"] = True
        last = i * seconds_per_beat
        placed += 1
    return placed


def limit_stock(sections: list[dict], enabled: bool, share: float = 0.25, diagrams: bool | None = None) -> int:
    """Keep stock-video and diagram beats to about a quarter of the video, never two in a row and never in the first two beats (the hook is BINK's). Returns how many stay."""
    allowed = {"stock"} if enabled else set()
    if enabled if diagrams is None else diagrams:
        allowed.add("diagram")
    flat = [beat for section in sections for beat in section["beats"]]
    kept, last = 0, -2
    for index, beat in enumerate(flat):
        if beat.get("media") not in ("stock", "diagram"):
            continue
        if beat["media"] not in allowed or index < 2 or index - last < 2 or kept >= max(1, round(len(flat) * share)) or not beat.get("stock_query", "").strip():
            beat["media"], beat["stock_query"] = "image", ""
            continue
        kept += 1
        last = index
    return kept


def limit_bink(sections: list[dict], share: float = 0.2) -> int:
    """The writer puts BINK in far more beats than asked (87% in one video). Take him out of the extra ones, spread evenly, never from the hook or a big reveal. Returns how many."""
    flat = [beat for section in sections for beat in section["beats"]]
    with_bink = [i for i, beat in enumerate(flat) if beat.get("bink", "none") != "none"]
    removed = 0
    for i in with_bink:  # never in two beats in a row: the second one goes
        if i > 0 and flat[i - 1].get("bink", "none") != "none":
            flat[i]["bink"] = "none"
            removed += 1
    with_bink = [i for i, beat in enumerate(flat) if beat.get("bink", "none") != "none"]
    extra = len(with_bink) - round(len(flat) * share)
    candidates = [i for i in with_bink if i >= 2 and not flat[i].get("impact")]
    if extra <= 0 or not candidates:
        return removed
    extra = min(extra, len(candidates))
    step = len(candidates) / extra
    chosen = {candidates[int(k * step)] for k in range(extra)}
    for i in chosen:
        flat[i]["bink"] = "none"
    return removed + len(chosen)


DRAMATIC_EVERY = 100.0  # seconds of video between two dramatic pauses
DRAMATIC_PAUSE = 2.0  # seconds of silence: the voice stops, the music swells, then the voice comes back with the next big fact


def place_pauses(sections: list[dict], seconds_per_beat: float = SECONDS_PER_BEAT) -> int:
    """Put a silent breath before a twist about every 100 seconds (never in the opening hook or the last lines). Returns how many were placed."""
    flat = [beat for section in sections for beat in section["beats"]]
    starts = {id(beat): index == 0 for section in sections for index, beat in enumerate(section["beats"])}
    last, placed, index = 0.0, 0, 0
    while index < len(flat) - 2:
        if index * seconds_per_beat < 35.0 or index * seconds_per_beat - last < DRAMATIC_EVERY:
            index += 1
            continue
        window = flat[index:min(index + 5, len(flat) - 2)]
        pick = next((beat for beat in window if beat.get("impact") or starts[id(beat)]), window[0])
        pick["pause_before"] = DRAMATIC_PAUSE
        last = (index + window.index(pick)) * seconds_per_beat
        index += window.index(pick) + 1
        placed += 1
    return placed


def flat_beats(script: dict) -> list[dict]:
    """Every beat in order with its number, and the section it belongs to."""
    beats = []
    for section_index, section in enumerate(script["sections"]):
        for beat in section["beats"]:
            beats.append({**beat, "number": len(beats) + 1, "section": section_index})
    return beats


# ---------------------------------------------------------------- topic ideas
def topic_ideas(agent: StoryAgent, niche: str, avoid: list[str], language: str = "en", count: int = 10, short: bool = False) -> list[dict]:
    name = "Hindi (Devanagari)" if language == "hi" else "English"
    kind = (
        "You suggest topics for a YouTube SHORTS channel (vertical videos of 45 to 90 seconds) with a friendly cartoon guide. Each topic is ONE surprising true story, "
        "fact or 'why' question that people already search for and that can be told completely in under a minute, with a strong first-second hook and simple, well-established facts (no conspiracy, no unverified claims). "
        if short else
        "You suggest topics for a long YouTube explainer channel with a friendly cartoon guide. Each topic is a surprising 'what / why / how' question that "
        "makes people click and that can be explained in about six minutes with simple, well-established facts (no conspiracy, no unverified claims). "
    )
    system = kind + (
        f"Write both `title` and `hook` in {name}, in simple everyday words; for Hindi use the way people really talk (Hinglish: common English words such as किस, ब्रेन, साइंस written in Devanagari, not heavy textbook Hindi). "
        "Prefer topics with a big, proven audience in India (famous events, everyday mysteries, the body, space, history people learnt in school) over obscure ones. "
        "`search`: the 2 to 5 words people would type into YouTube to find exactly this topic, in Roman letters (Hinglish or English), for example \"voyager 1 kahan hai\". "
        "Reply with one JSON object only: {\"ideas\": [{\"title\": \"curiosity title\", \"hook\": \"one sentence on the surprising answer\", \"search\": \"what people type\"}]}."
    )
    user = f"Channel niche: {niche}\nSuggest {count} topics.\nAvoid these (already made): {', '.join(avoid[-30:]) or 'none'}."
    return [{"title": clean(idea.title), "hook": clean(idea.hook), "search": clean(idea.search)[:60]} for idea in _ask(agent, system, user, Ideas, temperature=0.9).ideas if clean(idea.title)]


def cached_topic_ideas(path: Path, agent: StoryAgent, niche: str, avoid: list[str], refresh: bool = False, language: str = "en") -> list[dict]:
    """Ideas are asked once a day (per language) and kept, so the page opens instantly and the model is used sparingly."""
    if not refresh and path.is_file():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("date") == date.today().isoformat() and cached.get("language", "en") == language and cached.get("ideas"):
            return cached["ideas"]
    ideas = topic_ideas(agent, niche, avoid, language)
    path.write_text(json.dumps({"date": date.today().isoformat(), "language": language, "ideas": ideas}, ensure_ascii=False, indent=1), encoding="utf-8")
    return ideas
