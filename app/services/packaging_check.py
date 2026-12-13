"""The packaging gate: titles and thumbnail words are judged by plain rules, and a finished thumbnail picture is looked at, before anything is published.

Why (the channels' own numbers, docs/VIDEO_RULES.md "What the Bink channel's own numbers say"): the videos with a vague thumbnail promise ("Jheel se kya nikla?", "Ye zinda kaise hai?")
got almost no views, the one with a concrete number and a visible danger ("31 FOOT", a whale hitting a boat) got 152. A rule is only a hint for the writer: a failing text is written
again once with the reasons, and what still fails is listed for the owner (`LongMetadata.packaging_notes`); nothing here ever blocks a video.

Rules for the thumbnail words: 2 to 9 words; not starting with a pronoun that points at nothing (ye, yeh, wo, is, this, that); concrete = a number, or at least two different words
of the video's own subject (its title, key facts, objects, people). Rules for a title: not starting with such a pronoun, concrete in the same way, at most 70 characters (phones cut longer ones).
"""
from __future__ import annotations

import re
from pathlib import Path

POINTING = {"ye", "yeh", "yah", "wo", "woh", "vo", "voh", "is", "iss", "isse", "iska", "iski", "isko", "this", "that", "these", "those", "it"}
STOP = {
    "kya", "kaise", "kyun", "kyu", "kab", "kaun", "kahan", "hai", "hain", "tha", "thi", "the", "hota", "hoti", "hote", "hua", "hui", "hue", "nikla", "nikli", "gaya", "gayi", "gaye", "liya", "diya",
    "mein", "men", "me", "se", "ka", "ki", "ke", "ko", "ne", "par", "aur", "ya", "bhi", "hi", "to", "nahi", "nahin", "sach", "jaan", "dekho", "janiye", "aapka", "aapki", "aapke", "apna", "apni",
    "ek", "yeh", "ye", "wo", "woh", "iss", "isse", "uska", "uski", "unka", "unki", "kuch", "sab", "bahut", "kitna", "kitne", "kaisa", "the", "and", "for", "with", "from", "that", "this", "what", "how", "why",
    "insaan", "logon", "log", "hum", "aap", "video",
}
TOKEN = re.compile(r"[^\s\d.,!?;:'\"()\[\]{}\-–—/|#@&+*=<>~`]+")
MAX_TITLE = 70


def tokens(text: str) -> list[str]:
    return [item.lower() for item in TOKEN.findall(text or "")]


def subject_words(script: dict) -> set[str]:
    """The words that belong to THIS video (title, hook, on-screen facts, objects, people), without the filler words every title has."""
    parts = [script.get("title", ""), script.get("title_hindi", ""), script.get("hook", "")]
    for section in script.get("sections", []):
        parts += [str(beat.get("show_label", "")) for beat in section.get("beats", []) if beat.get("show_label")]
    parts += [str(item.get("name", "")) for item in script.get("objects", []) or []]
    parts += [str(person.get("name", "")) for person in (script.get("cast") or {}).get("people", [])]
    return {word for part in parts for word in tokens(part) if len(word) >= 3 and word not in STOP and word not in POINTING}


def concrete(text: str, subject: set[str]) -> bool:
    """A number, or two different words of the video's own subject."""
    if re.search(r"\d", text or ""):
        return True
    if len(subject) < 3:
        return True  # the script gives too few subject words to judge with: only the other rules apply
    return len({word for word in tokens(text) if word in subject}) >= 2


def thumbnail_problems(text: str, script: dict, subject: set[str] | None = None) -> list[str]:
    text = " ".join((text or "").split())
    subject = subject if subject is not None else subject_words(script)
    words = tokens(text)
    spoken = [item for item in text.split() if any(char.isalnum() for char in item)]  # numbers count as words here ("67,800 साल" is two)
    problems: list[str] = []
    if len(spoken) < 2:
        problems.append("only one word: it does not tell what happened")
    if len(spoken) > 9:
        problems.append("more than 9 words: unreadable on a phone")
    if words and words[0] in POINTING and not re.search(r"\d", text):
        problems.append(f"starts with \"{words[0]}\", which points at nothing the viewer has seen")
    if words and not concrete(text, subject):
        problems.append("no number and not two words of the video's own subject: it is a vague promise")
    return problems


def title_problems(title: str, script: dict, subject: set[str] | None = None) -> list[str]:
    title = " ".join((title or "").split())
    subject = subject if subject is not None else subject_words(script)
    words = tokens(title)
    problems: list[str] = []
    if len(title) > MAX_TITLE:
        problems.append(f"{len(title)} characters: phones cut it after about {MAX_TITLE}")
    if words and words[0] in POINTING and not re.search(r"\d", title):
        problems.append(f"starts with \"{words[0]}\", which points at nothing")
    if words and not concrete(title, subject):
        problems.append("no number and not two words of the video's own subject")
    return problems


def audit(titles: list[str], thumbnail_texts: list[str], script: dict) -> dict:
    """{'titles': {index: [problems]}, 'thumbnails': {index: [problems]}} for everything that fails."""
    subject = subject_words(script)
    found_titles = {i: p for i, title in enumerate(titles) if (p := title_problems(title, script, subject))}
    found_thumbs = {i: p for i, text in enumerate(thumbnail_texts) if (p := thumbnail_problems(text, script, subject))}
    return {"titles": found_titles, "thumbnails": found_thumbs}


def feedback(titles: list[str], thumbnail_texts: list[str], found: dict) -> str:
    """The reasons, in the words given to the writer for the second try."""
    lines = [f"- title {i + 1} \"{titles[i]}\": " + "; ".join(reasons) for i, reasons in found["titles"].items()]
    lines += [f"- thumbnail headline {i + 1} \"{thumbnail_texts[i]}\": " + "; ".join(reasons) for i, reasons in found["thumbnails"].items()]
    return "\n".join(lines)


def notes(found: dict, titles: list[str], thumbnail_texts: list[str]) -> list[str]:
    """What still fails after the second try, for the owner to read next to the kit."""
    return [*(f"Title {i + 1} \"{titles[i]}\": " + "; ".join(reasons) for i, reasons in found["titles"].items()),
            *(f"Thumbnail words {i + 1} \"{thumbnail_texts[i]}\": " + "; ".join(reasons) for i, reasons in found["thumbnails"].items())]


# ---------------------------------------------------------------- a finished thumbnail picture
THUMBNAIL_QUESTION = (
    "You judge ONE finished YouTube thumbnail (shown at full size) for a viewer scrolling on a phone. Reply with JSON only: "
    '{"problems": [], "shows": "what the picture itself shows, in 12 words", "event_visible": true}. '
    "`problems`: list ONLY clear mistakes, each as a few plain words, and only when you are certain: "
    "(1) a word that is misspelled or that is cut through mid-letter by the picture edge, or words that are unreadable against the background; "
    "(2) a pixel-mosaic or censor block over a person, a blurry or pixelated picture, or visible AI damage (extra fingers, a melted face, a doubled character); "
    "(3) the words and the picture are about different things. "
    "Dark pictures, black areas, several elements in one scene and text close to the edge are NORMAL and are not problems. When in doubt, no problem. "
    "`event_visible`: true only when the picture ITSELF shows something dramatic or strange happening (a danger, a collision, a discovery, a clear before and after); "
    "false when it is a calm scene, a plain background, or a person only pointing, posing or smiling at something."
)


def thumbnail_image_problems(path: Path, config) -> tuple[list[str], str]:
    """(problems, what it shows) for a finished thumbnail file. Plain pixel checks first (size, black bars, blur), then one question to the vision checkers.
    The vision step is skipped (and says so) when no checker answers."""
    import cv2

    from . import picture_check

    image = cv2.imread(str(path))
    if image is None:
        return ["the file is not a picture"], ""
    height, width = image.shape[:2]
    problems: list[str] = []
    if width < 1280 or height < 720:
        problems.append(f"{width}x{height} is smaller than 1280x720")
    if abs(width / height - 16 / 9) > 0.05:
        problems.append("not 16:9")
    if path.stat().st_size > 2_000_000:
        problems.append("larger than YouTube's 2 MB limit")
    sharp = cv2.Laplacian(cv2.cvtColor(cv2.resize(image, (1280, 720)), cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
    if sharp < 60:
        problems.append("blurry: almost no sharp edges")
    shows = ""
    try:
        from .explainer import check_gemini_key

        key = check_gemini_key(config)
        answer = picture_check.ask_vision(path, THUMBNAIL_QUESTION, key, config.explainer_check_model or config.explainer_check_models or config.gemini_text_model, config.groq_api_key, config.explainer_check_groq_model)
        shows = str(answer.get("shows", ""))[:160]
        problems += [str(item)[:120] for item in answer.get("problems", []) if str(item).strip()]
        if answer.get("event_visible") is False:
            problems.append("no event is visible: a calm scene or a person only pointing; show the danger or the strange thing itself")
    except picture_check.CheckUnavailable:
        problems.append("(the picture checkers were busy: only the pixel checks ran)")
    return problems, shows
