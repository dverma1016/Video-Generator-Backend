"""A second pair of eyes on a script before any picture or voice is made. It never changes the script and never blocks the video: it only marks lines for the user.

Checked on every look (cheap rules): a Hindi sentence that seems to have lost its helping verb ("सिग्नल भेजते।"), a line that is too long for one picture,
Roman letters or digits the voice reads badly, filler phrases.
Checked once per line by a small model (kept in script_review.json): a claim that sounds invented or too sure, and a line that wanders off the topic."""
import hashlib
import json
import re
from pathlib import Path

from pydantic import BaseModel

REVIEW_FILE = "script_review.json"
SENTENCE = re.compile(r"[^।.?!]+[।.?!]*")
HELPERS = ("है", "हैं", "था", "थी", "थे", "थीं", "हूँ", "हो", "होगा", "होगी", "होंगे", "गया", "गई", "गए", "चाहिए", "सकता", "सकती", "सकते")
OPEN_ENDING = re.compile(r"(ता|ती|ते|तीं|रहा|रही|रहे)$")
FILLER = ("इस वीडियो में", "आज के वीडियो", "चलिए शुरू करते", "चलो शुरू करते", "जैसा कि आप जानते", "in this video", "let us begin", "let's begin")
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
MAX_WORDS = 26


def rule_flags(text: str, hindi: bool) -> list[str]:
    """What the simple rules notice in one line (plain words for the user)."""
    flags: list[str] = []
    words = text.split()
    if len(words) > MAX_WORDS:
        flags.append(f"Long line ({len(words)} words): one picture stays on screen for all of it. Consider two lines.")
    if hindi and DEVANAGARI.search(text):
        spoken = re.sub(r"[“\"][^”\"]*[”\"]", " ", text)  # quoted speech may be a fragment on purpose
        for sentence in SENTENCE.findall(spoken):
            last = sentence.strip().rstrip("।.?!॥,; ").split()
            if len(last) >= 3 and OPEN_ENDING.search(last[-1]) and last[-1] not in HELPERS and sentence.strip().endswith(("।", ".")):
                flags.append(f"This sentence may be missing its helping verb (है, हैं, था...): \"...{' '.join(last[-3:])}\"")
                break
        if LATIN_WORD.search(text):
            flags.append("Roman letters in the narration: the voice may read them badly. Write the word in Devanagari.")
        if re.search(r"\d", text):
            flags.append("Digits in the narration: write numbers the way they are said.")
    lowered = text.lower()
    if any(phrase in lowered for phrase in FILLER):
        flags.append("Filler: this line does not move the story forward.")
    return flags


GREETING = re.compile(r"नमस्ते|नमस्कार|दोस्तों|दोस्त\b|स्वागत|आज हम|आज के वीडियो|इस वीडियो में|\bnamaste\b|\bdoston\b|\bwelcome\b|\baaj hum\b|\bis video (?:mein|me)\b|\bhello\b|\bhi guys\b", re.I)
OPENING_WORDS = 75  # about 30 seconds of narration


def opening_flags(beats: list[dict]) -> dict[int, list[str]]:
    """{beat number: notes} for the first 30 seconds. Both channels lose most viewers within the first minute (long videos keep about 15% of the video): the opening must
    start with the strongest fact or event, not a greeting, and the first 30 seconds (about 75 words) must contain a hook or a reveal (an impact beat or a question)."""
    found: dict[int, list[str]] = {}
    words = 0
    hooked = False
    for beat in beats:
        text = str(beat.get("text", ""))
        if words >= OPENING_WORDS:
            break
        if GREETING.search(text):
            found.setdefault(beat["number"], []).append("Opens with a greeting or an introduction. Start with the strongest fact or event of the story; greet later, if at all.")
        hooked = hooked or bool(beat.get("impact")) or "?" in text or "？" in text
        words += len(text.split())
    if beats and not hooked:
        found.setdefault(beats[0]["number"], []).append(f"The first 30 seconds (about {OPENING_WORDS} words) have no hook or reveal. Put the strongest fact, number or question first, and show the payoff before the setup.")
    return found


class Issue(BaseModel):
    beat: int
    issue: str


class Issues(BaseModel):
    issues: list[Issue] = []


PROMPT = """You are a careful fact and story editor of an explainer video. You get the title and the narration beat by beat (number: line). Numbers and years are written as Hindi words: read them exactly and never restate them with a different year.
Report ONLY problems you are SURE about, at most 5, each as the beat number and one short English sentence that tells the writer what to check. When you are not sure, stay silent: a false alarm wastes the writer's time. Report:
- a statistic, study, quote or name that is almost certainly invented;
- a debated or uncertain claim that the line states as a plain certain fact (a line that already says "researchers believe", "maybe" or "it is debated" is fine);
- a line that is clearly off the topic of the video, or that only repeats an earlier line;
- anything sexual, graphic, hateful or not advertiser friendly.
NOT a problem: a disclaimer such as "see a doctor if you have trouble", made-up story characters that the script itself calls made-up, well-established facts and widely taught history. When the script is fine return an empty list. Reply with JSON only: {"issues": [{"beat": 0, "issue": ""}]}"""


def _key(title: str, beats: list[dict]) -> str:
    return hashlib.sha1((title + "\n" + "\n".join(beat["text"] for beat in beats)).encode("utf-8")).hexdigest()[:16]


def model_flags(root: Path, title: str, beats: list[dict], providers, force: bool = False) -> dict[str, list[str]]:
    """The model's remarks per beat number (as text). Made once for a version of the script; an edited script keeps its old remarks until `force`."""
    from .llm import ask_json
    path = root / REVIEW_FILE
    saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    key = _key(title, beats)
    if saved.get("key") == key and not force:
        return saved.get("flags", {})
    if saved and not force:
        return saved.get("flags", {})  # the script was edited after the review: the remarks stay until the user asks for a new check
    lines = "\n".join(f"{beat['number']}: {' '.join(beat['text'].split())[:260]}" for beat in beats)
    numbers = {beat["number"] for beat in beats}
    issues = Issues.model_validate_json(ask_json(providers, PROMPT, f"TITLE: {title}\n{lines}", Issues.model_json_schema())).issues
    flags: dict[str, list[str]] = {}
    for item in issues[:8]:
        if item.beat in numbers and item.issue.strip():
            flags.setdefault(str(item.beat), []).append(" ".join(item.issue.split())[:220])
    path.write_text(json.dumps({"key": key, "flags": flags}, ensure_ascii=False), encoding="utf-8")
    return flags


def saved_flags(root: Path) -> tuple[dict[str, list[str]], bool]:
    """(the model's remarks, was a review ever done)."""
    path = root / REVIEW_FILE
    if not path.is_file():
        return {}, False
    return json.loads(path.read_text(encoding="utf-8")).get("flags", {}), True
