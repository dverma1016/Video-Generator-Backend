"""Long explainer videos (6-10 minutes, 16:9, Hindi or English, one recurring character).

Stages, each safe to repeat (finished work is kept on disk): script -> [approval] -> pictures -> voice -> render -> publishing kit (research, titles, description, tags, and external-AI thumbnail prompts).
When a free daily quota runs out (Cloudflare pictures, Gemini voice) the project pauses and continues by itself after the reset."""
import json
import re
import shutil
import subprocess
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ..config import REPOSITORY_ROOT, get_config
from .bink_assets import BinkAssetLibrary, pose_score
from .cloudflare_images import CloudflareImages, ImageFlagged, ImageQuotaExhausted
from .llm import Providers
from . import cast as casting
from . import layer_studio, visual_themes
from . import objects as subjects
from . import continuity, editing_director, foley, picture_check, production_quality, reference_image, script_import, script_review, stock_video, topic_intelligence
from . import channels
from .explainer_package import LongMetadata, build_metadata, external_thumbnail_prompt, fallback_concepts, render_text
from .explainer_research import brief, research
from .explainer_story import cached_topic_ideas, flat_beats, topic_ideas, write_script
from .sound_design import SoundDesigner
from .story_agent import StoryAgent
from .video_editor import Shot, VideoEditor
from .voice_agent import VoicePaused, VoiceStudio, assemble_voice_track, build_blocks, split_names
from .youtube_meta import metadata_path

STYLE = (
    "Bright, cheerful, colourful flat-painted illustration in the style of a modern YouTube explainer cartoon: vivid saturated colours, clean simple shapes, "
    "soft painterly backgrounds, warm natural light. Wide 16:9 landscape composition. No text, no letters, no numbers, no logos, no watermark."
)
IMAGE_WORKERS = 3
VARIANTS = (  # a regenerated picture is asked for with a different look, so the answer is not the same picture again
    "", "Use a different camera angle and composition.", "Use different colours and lighting and a different framing.",
    "Show it from a very different viewpoint with a fresh composition.",
)
PACE = " Speak at a natural, lively conversational pace, steady and never dragging or hurried."  # (no word here may be one of the pace cues the voice studio reacts to)
MOODS = (  # the director's notes the script writer gives are grouped into a few moods, so neighbouring beats of one mood are recorded as one take
    (("amaz", "awe", "wonder", "mysteri", "revere", "astonish", "surpris"), "amazed, full of wonder and discovery"),
    (("playful", "teas", "humo", "funny", "cheek", "smil", "witty"), "playful and teasing, with a smile in the voice"),
    (("excit", "energ", "upbeat", "enthusias", "triumph", "dramatic", "intens", "bold"), "excited and energetic, building up"),
    (("serious", "grave", "ominous", "somber", "stern", "warning", "firm"), "serious and measured, with weight"),
    (("thought", "reflect", "gentle", "wise", "tender", "calm", "inviting", "connect", "warm, soothing"), "warm, thoughtful and reflective"),
)
EXPLAINER_DELIVERY = "warm, natural, relaxed, friendly storytelling, like a clever friend explaining something fascinating"  # the same for every take: no big mood swings
CALM_NARRATOR = "a warm, curious storyteller who explains surprising facts to a friend, speaking at a steady, moderate, clear pace that is easy to follow, never rushing"
DEFAULT_MOOD = "curious, warm, conversational storytelling like a friend sharing a fascinating fact"
NARRATOR = (
    "a warm, charismatic Hindi YouTuber who explains surprising facts to a close friend: expressive, genuinely curious, with natural emphasis, little jokes and real pauses, "
    "never sounding like someone reading a script"
)


BALANCED_NARRATOR = (
    "a warm, natural Hindi storyteller: calm, clear and conversational most of the time, and genuinely feeling the moment when the story turns quiet, tense, sad, serious "
    "or surprising; never over-acted, never sounding like someone reading a script"
)
EMOTIONS = (  # a line's director's note -> the feeling of its take; any other line keeps the calm, natural base voice
    (("whisper", "hush", "murmur"), "a hushed, intimate near-whisper, close to the listener"),
    (("dread", "ominous", "fear", "scared", "terrif", "tense", "chill", "creep", "eerie"), "low and tense, with quiet dread building under the words"),
    (("sad", "grief", "tear", "heavy", "sorrow", "mourn", "heartbreak", "somber", "sombre", "emotional", "tender"), "soft and heavy-hearted, with real sadness and gentle pauses"),
    (("shock", "stunned", "disbelief", "horrif"), "stunned, almost in disbelief, letting every word land"),
    (("amaz", "awe", "wonder", "astonish", "marvel"), "amazed and full of wonder"),
    (("serious", "grave", "stern", "warning", "solemn"), "serious and measured, with weight"),
    (("urgent", "panic", "frantic", "excit", "thrill", "triumph", "dramatic", "intens"), "urgent and gripping, building up"),
)
REVEAL = "the big reveal: a short breath before the key words, then say them with weight"

# Emotion style 2 (projects made from 2026-12-01): the situation is really performed - a true whisper, a frightened trembling voice - like the old Shorts did.
# The speed of a take is never changed (see natural_pace); only the performance changes. Older projects keep EMOTIONS above, so their approved takes stay valid.
PERFORMING_NARRATOR = (
    "a gifted Hindi audiobook narrator: calm, warm and conversational most of the time, but when the line is frightened, whispered, sad, shocked or tense "
    "the narrator truly performs that feeling as if living the moment (a real breathy whisper, a trembling frightened voice, a heavy sad voice); "
    "never theatrical shouting, never sounding like someone reading a script"
)
EMOTIONS_STRONG = (
    (("whisper", "hush", "murmur", "secret"), "a real whisper: breathy, very soft and close to the listener, almost no voice, as if telling a secret in the dark"),
    (("fear", "afraid", "fright", "scared", "terrif", "panic", "trembl", "petrif", "horror", "nervous", "anxious", "breathless"),
     "frightened and shaky: the breath catches, the voice trembles and is unsteady, as if it is happening right now"),
    (("dread", "ominous", "tense", "chill", "creep", "eerie", "suspense"), "low and tense, with quiet dread building under every word, holding the breath"),
    (("sad", "grief", "tear", "heavy", "sorrow", "mourn", "heartbreak", "somber", "sombre", "emotional", "tender", "despair", "hopeless"),
     "heavy-hearted and close to tears, soft, with real sadness and gentle pauses"),
    (("shock", "stunned", "disbelief", "horrif"), "stunned, almost in disbelief, letting every word land"),
    (("amaz", "awe", "wonder", "astonish", "marvel"), "amazed and full of wonder"),
    (("serious", "grave", "stern", "warning", "solemn"), "serious and measured, with weight"),
    (("urgent", "frantic", "excit", "thrill", "triumph", "dramatic", "intens", "desperate"), "urgent and gripping, building up"),
    (("relief", "hope", "joy", "happy", "laugh"), "warm relief and hope, a smile in the voice"),
)


def emotion_directions(beats: list[dict], strong: bool = False) -> list[str]:
    """The voice direction of every beat: the calm natural base, and a real emotion only where the line needs one (its note says so, or it is the section's big reveal).
    A single calm line between two lines of the same feeling takes that feeling too, so the take is not cut into tiny pieces. strong=True: emotion style 2."""
    table = EMOTIONS_STRONG if strong else EMOTIONS
    directions = []
    for beat in beats:
        note = beat.get("delivery", "").lower()
        feeling = next((direction for words, direction in table if any(word in note for word in words)), "")
        directions.append(feeling or (REVEAL if beat.get("impact") else EXPLAINER_DELIVERY))
    for i in range(1, len(directions) - 1):
        if directions[i] == EXPLAINER_DELIVERY and directions[i - 1] == directions[i + 1] != EXPLAINER_DELIVERY:
            directions[i] = directions[i - 1]
    return directions


def mood_direction(delivery: str) -> str:
    """One of a few clear performance directions for a beat's note (so a take is expressive but the voice never swings wildly)."""
    text = delivery.lower()
    for words, direction in MOODS:
        if any(word in text for word in words):
            return direction + "." + PACE
    return DEFAULT_MOOD + "." + PACE
ACCENTS = {"dark": "boom", "horror": "sting", "warm": "chime", "calm": "chime", "light": "ding", "epic": "epic"}
ACTIVE = {"queued", "running"}

class _Line:
    """Bounded FIFO queue with explicit priority and cooperative handoff."""

    def __init__(self, slots: int = 1) -> None:
        self._changed = threading.Condition()
        self._line: list[str] = []
        self._active: dict[str, None] = {}
        self.slots = slots

    def join(self, project_id: str, front: bool = False) -> None:
        """Take a place in line now (before the project's job thread is running), so nobody can slip in between."""
        with self._changed:
            if project_id in self._line or project_id in self._active:
                return
            self._line.insert(0, project_id) if front else self._line.append(project_id)
            self._changed.notify_all()

    @contextmanager
    def turn(self, project_id: str, *, reserved: bool = False):
        if not reserved:
            self.join(project_id)
        with self._changed:
            while project_id in self._line:
                if len(self._active) < self.slots and self._line[0] == project_id:
                    self._line.pop(0)
                    self._active[project_id] = None
                    self._changed.notify_all()
                    break
                self._changed.wait()
            acquired = project_id in self._active
        try:
            yield acquired
        finally:
            if acquired:
                with self._changed:
                    self._active.pop(project_id)
                    self._changed.notify_all()

    def requeue_after(self, project_id: str, priority: str) -> None:
        with self._changed:
            index = self._line.index(priority) + 1 if priority in self._line else 0
            self._line.insert(index, project_id)

    def remove(self, project_id: str) -> bool:
        with self._changed:
            if project_id not in self._line:
                return False
            self._line.remove(project_id)
            self._changed.notify_all()
            return True

    def move_to_front(self, project_id: str) -> bool:
        with self._changed:
            if project_id not in self._line:
                return False
            self._line.remove(project_id)
            self._line.insert(0, project_id)
            self._changed.notify_all()
            return True

    def snapshot(self) -> tuple[str | None, list[str]]:
        active, waiting = self.active_snapshot()
        return next(iter(active), None), waiting

    def active_snapshot(self) -> tuple[list[str], list[str]]:
        with self._changed:
            return list(self._active), list(self._line)


_state_lock = threading.RLock()
_running: set[str] = set()
_one_at_a_time = _Line(slots=1)  # one video works at a time; "Run now" makes the working one step aside and pause
_cancelling: set[str] = set()  # projects the user cancelled while they work: the next progress write stops the job
_stepping_aside: dict[str, str] = {}
_package_jobs: set[str] = set()
_shared_poses_lock = threading.Lock()
_render_slot = threading.Lock()
_image_slots = threading.BoundedSemaphore(IMAGE_WORKERS)


BUSY = ("429", "rate limit", "overloaded", "high demand", "503", "502", "504", "unavailable", "timed out", "timeout", "connection", "temporarily", "could not be made", "retries")
DAILY = ("per day", "daily", "quota", "(tpd)")
MAX_AUTO_RETRIES = 40


def pause_for(message: str) -> tuple[str, int] | None:
    """(what to tell the user, minutes to wait) when an error is only a busy or limited AI service, otherwise None (a real failure)."""
    text = message.lower()
    if any(word in text for word in DAILY):
        return "An AI service has used up its free daily limit", 120
    if any(word in text for word in BUSY):
        return "An AI service is busy or rate-limited right now", 4
    return None


class Paused(Exception):
    def __init__(self, message: str, resume_after: datetime) -> None:
        super().__init__(message)
        self.message, self.resume_after = message, resume_after


class Cancelled(BaseException):
    """The user cancelled the project. A BaseException on purpose: the stages' own `except Exception` handlers must not swallow it."""


class SteppedAside(BaseException):
    """Another project was asked for now: this one goes back to the line and later continues where it stopped. A BaseException for the same reason as Cancelled."""


# ---------------------------------------------------------------- storage
def root_dir() -> Path:
    root = get_config().explainer_output_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def new_id() -> str:
    prefix = date.today().strftime("%Y-%m-%d")
    taken = [int(path.name.rsplit("_", 1)[1]) for path in root_dir().iterdir() if path.name.startswith(prefix + "_") and path.name.rsplit("_", 1)[1].isdigit()]
    return f"{prefix}_{max(taken, default=0) + 1:03d}"

def reserve_project_id() -> str:
    with _state_lock:
        project_id = new_id()
        project_dir(project_id).mkdir()
        return project_id


def is_short(state: dict) -> bool:
    """A vertical Short made on this pipeline (a project without a format is a long video)."""
    return state.get("format") == "short"


def frame_size(state: dict) -> tuple[int, int]:
    """The picture size Cloudflare makes: 16:9 for a long video (1920 px, sharp in a 2K render), 9:16 for a Short."""
    return (768, 1344) if is_short(state) else (1920, 1088)


def generation_size(state: dict) -> tuple[int, int]:
    """The size asked from the picture model. 1344x768 (the proven size) always gives ONE picture; at 1920 px the model drew comic-page collages of 3-5 panels."""
    return (768, 1344) if is_short(state) else (1344, 768)


def project_dir(project_id: str) -> Path:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{3}", project_id):
        raise ValueError("Invalid project identifier")
    return root_dir() / project_id


def read_state(project_id: str) -> dict:
    with _state_lock:
        path = project_dir(project_id) / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("Invalid project state")
        return state


def state_or_empty(project_id: str) -> dict:
    """The project's state, or {} when it has none yet (then it is made the way a long video always was)."""
    try:
        return read_state(project_id)
    except FileNotFoundError:
        return {}


SCRIPT_EVENT_LIMIT = 48
ACTIVITY_LIMIT = 100
_COUNTER_LINE = re.compile(r"^(?P<head>.*?)(?P<done>\d+)\s*(?:of|/)\s*(?P<total>\d+)(?P<tail>.*)$")


def _log_activity(state: dict, changes: dict, timestamp: str) -> None:
    """The live log the studio shows at the bottom of every page: one short line each time the project says something new (any stage), newest last.
    A counter such as 'Pictures 41 of 91' moves in place instead of adding a line per picture."""
    status, message = changes.get("status"), changes.get("message")
    stage = changes.get("stage", state.get("stage", ""))
    level, text = "info", None
    if message is not None and message != state.get("message"):
        text = " ".join(str(message).split())[:160]
    if status in ("failed", "paused", "completed", "cancelled") and status != state.get("status"):
        level = {"failed": "error", "paused": "warn", "cancelled": "warn", "completed": "ok"}[status]
        text = text or {"failed": "Stopped.", "paused": "Paused.", "cancelled": "Cancelled.", "completed": "Finished."}[status]
    if not text:
        return
    events = list(state.get("activity") or [])
    last = events[-1] if events else None
    now, before = _COUNTER_LINE.match(text), _COUNTER_LINE.match(last["text"]) if last else None
    if last and now and before and now["head"] == before["head"] and last.get("stage") == stage:
        events[-1] = {**last, "at": timestamp, "text": text, "level": level}
    elif last and last["text"] == text:
        return
    else:
        events = [*events[-(ACTIVITY_LIMIT - 1):], {"id": (last or {}).get("id", 0) + 1, "at": timestamp, "stage": stage, "level": level, "text": text}]
    state["activity"] = events


def write_state(project_id: str, *, script_event: tuple[str, str] | None = None, **changes) -> dict:
    with _state_lock:
        if project_id in _cancelling and changes.get("status") not in ("cancelled", "completed"):
            raise Cancelled(project_id)
        if project_id in _stepping_aside and changes.get("status") not in ("queued", "cancelled", "completed"):
            raise SteppedAside(project_id)
        path = project_dir(project_id) / "state.json"
        state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        timestamp = datetime.now(timezone.utc).isoformat()
        if state.get("stage") == "script" and script_event is None:
            script_event = {
                "paused": ("pause", "Paused by a provider limit. Saved work will be reused."),
                "failed": ("error", "Script preparation stopped. See the project error."),
                "cancelled": ("pause", "Script preparation cancelled. Saved work is still available."),
            }.get(changes.get("status", ""))
        if script_event:
            phase, message = script_event
            events = state.get("script_events") or []
            last = events[-1] if events else {}
            if (phase, message) != (last.get("phase"), last.get("text")):
                event = {"id": last.get("id", 0) + 1, "at": timestamp, "phase": phase, "text": message}
                state["script_events"] = [*events[-(SCRIPT_EVENT_LIMIT - 1):], event]
        _log_activity(state, changes, timestamp)
        state.update(changes)
        state["updated_at"] = timestamp
        temporary = path.with_name("state.json.part")  # written whole, then swapped in: a stop in the middle of a write never leaves an empty state
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(path)
        return state


_list_cache: dict = {"key": None, "items": []}


def list_projects() -> list[dict]:
    # The studio asks for this list every few seconds. Reading and parsing every state.json each time is wasted work, so
    # the list is rebuilt only when a state file really changed (one cheap stat per project instead of a full read).
    stamps = [str(root_dir())]
    for path in sorted(root_dir().iterdir(), reverse=True):
        try:
            info = (path / "state.json").stat()
            stamps.append((path.name, info.st_mtime_ns, info.st_size))
        except OSError:
            continue
    key = tuple(stamps)
    if _list_cache["key"] == key:
        return list(_list_cache["items"])
    projects = _build_project_list()
    _list_cache["key"], _list_cache["items"] = key, projects
    return list(projects)


def _build_project_list() -> list[dict]:
    projects = []
    for path in sorted(root_dir().iterdir(), reverse=True):
        if (path / "state.json").is_file():
            try:
                state = read_state(path.name)
                if not isinstance(state.get("status"), str):
                    raise ValueError("Missing project status")
            except (OSError, ValueError):  # one damaged project must not hide all the others
                state = {"id": path.name, "title": path.name, "status": "failed", "stage": "", "progress": 0,
                         "message": "This project's state file could not be read. Its pictures, voice and script are still in its folder."}
            projects.append({**{key: state.get(key) for key in ("title", "status", "stage", "progress", "message", "minutes", "seconds", "created_at")}, "id": path.name, "format": state.get("format") or "long", "channel": channels.channel_of(state)})
    return projects


def read_script(project_id: str) -> dict | None:
    path = project_dir(project_id) / "script.json"
    script = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    if script is not None and not channels.has_character(state_or_empty(project_id)):
        channels.strip_character(script)  # a channel without the host never shows him, even in a script saved before this rule
    return script


def write_script_file(project_id: str, script: dict) -> None:
    if not channels.has_character(state_or_empty(project_id)):
        channels.strip_character(script)  # in place: the caller keeps working with the same script
    (project_dir(project_id) / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")


SECOND = 1000  # picture slot of a beat's second shot: beat 7 has the slots 7 (the wide shot) and 1007 (the close shot of the same moment)
CLOSE_SHOT = (
    "Show this same moment as a different shot: a closer view on the main subject (the face and the hands, or the key object), "
    "a new composition in the same place, the same characters and the same illustration style."
)


def image_name(number: int) -> str:
    return f"beat_{number:03d}.jpg"


def beat_of(slot: int) -> int:
    return slot % SECOND


def picture_slots(script: dict, beats: list[dict]) -> list[tuple[int, dict]]:
    """Every picture the video needs: one per beat, or two per beat (wide, then close) in a script made with second pictures. A stock-video beat needs none."""
    beats = [beat for beat in beats if beat.get("media") not in ("stock", "diagram")]
    slots = [(beat["number"], beat) for beat in beats]
    if script.get("second_pictures"):
        slots += [(beat["number"] + SECOND, beat) for beat in beats]
    return sorted(slots, key=lambda item: (beat_of(item[0]), item[0]))


# ---------------------------------------------------------------- prompts
SINGLE_SCENE = "One single continuous scene filling the whole frame: not a comic page, no panels, no split screen, no collage, no character sheet layout, and every person appears only once."
FEAR_WORDS = ("fear", "afraid", "fright", "scared", "terrif", "panic", "petrif", "horror", "trembl")
PERSON_WORDS = (" man", "woman", " boy", "girl", "child", "person", "people", "face", "couple", "sailor", " he ", " she ", " they ", "family", "soldier", "worker", "mother", "father")
FEAR_FOCUS = (
    "This is a moment of intense fear: frame it as a close-up of the frightened person's face (head and shoulders fill most of the frame) with a clearly terrified expression - "
    "wide eyes, raised eyebrows, a tense open mouth, a drop of sweat. The background behind the face is painted soft and blurry, simple and darker, so only the face stands out. "
    "Keep the person's exact look and clothes. Keep the same flat 2D cartoon look as every other picture of the video (clean outlines, flat colours): never a 3D render, never a photo."
)


ANATOMY = (  # said positively: the small picture model follows "exactly two arms" better than "no extra arms"
    "Every person and character is drawn with correct, complete anatomy: exactly one head, two arms, two hands with five fingers, two legs and two feet, "
    "each limb clearly attached to its own body at the shoulder or hip, nothing floating or growing out of another body or object. "
    "Heads and faces are always fully inside the frame; a body is either shown whole or cropped cleanly at the chest or waist, never cut through the head, neck or face, never cut in half by an object. "
    "Faces have two well-drawn eyes of the same size and shape, level with each other, with round dark pupils looking in the same direction."
)


def shows_people(beat: dict, people: str = "") -> bool:
    """Whether this picture has people or a character in it (then it gets the anatomy rules)."""
    return bool(people) or beat.get("bink", "none") != "none" or any(word in f" {beat.get('image_prompt', '').lower()} " for word in PERSON_WORDS)


def is_fear_moment(beat: dict, people: str = "") -> bool:
    """A beat whose voice note or picture says a person is in intense fear (not just 'tense'), and a person can be shown."""
    text = f"{beat.get('delivery', '')} {beat.get('image_prompt', '')}".lower()
    if not any(word in text for word in FEAR_WORDS):
        return False
    return bool(people) or beat.get("bink", "none") != "none" or any(word in f" {beat.get('image_prompt', '').lower()} " for word in PERSON_WORDS)


SHORT_STYLE = STYLE.replace(
    "Wide 16:9 landscape composition.",
    "Tall vertical 9:16 portrait composition for a phone screen: one strong subject, large and close, the main action in the middle of the frame, rich detail in the background.",
)


PARALLAX_DEPTH = (
    "Built for a gliding camera with depth: clearly separate foreground, middle ground and background, with a strong main subject in front that is fully inside the frame (no limb or head cut by the edge) "
    "and a clean, readable outline against what is behind it; keep the far background calmer and lighter in detail than the subject; avoid thick fog, mirrors, water reflections and glass that hide where things are."
)
ERA_LOCK = (
    "Era lock: show only what existed in the era of this scene (people, clothes, tools, buildings, vehicles, light). A scene from the distant past (the first humans, farmers, Stone Age, ancient world) "
    "has no modern objects at all: no machines, tractors, cars, roads, plastic, glass windows, electric lights, screens or modern clothes. Only a scene that itself describes today is modern."
)


def build_image_prompt(beat: dict, setting: str, look: str, second: bool = False, people: str = "", visual_bible: str = "", short: bool = False, bink_sheet: bool = False, things: str = "", avoid: str = "", story: str = "", parallax: bool = False, style: str = "") -> str:
    parts = [style or (SHORT_STYLE if short else STYLE), visual_bible, f"The overall look of the video (not a list of things to put in this picture): {setting}.", f"Scene: {beat['image_prompt']}", ERA_LOCK, people, story,
             "Show ONLY the one place this scene describes; never combine a room with outer space or planets unless the scene itself asks for a view through a window."]
    if second:
        parts.append(CLOSE_SHOT)
    if is_fear_moment(beat, people):  # the picture follows the situation: a terrified face, the world around it blurred away
        parts.append(FEAR_FOCUS)
    if beat.get("bink", "none") != "none" and bink_sheet:
        parts.append(
            f"The cartoon character from the reference image ({look}) is in this picture: {beat['bink']}. "
            "His reference image is his exact look: the same warm-brown face, large brown eyes, three-shape black hair quiff, orange overshirt, cream spark-emblem T-shirt, navy trousers and cream sneakers. "
            "The reference already shows him in about the pose this scene needs. Draw him exactly ONCE, inside the scene (never as a separate panel or sticker), sized and lit to fit the scene, always with that look."
        )
    elif beat.get("bink", "none") != "none":
        parts.append(
            f"The cartoon character from the reference image ({look}) is in this picture: {beat['bink']}. "
            "Keep the character looking exactly like the reference image: the same face, black hair quiff, orange overshirt, cream spark-emblem T-shirt, navy trousers and cream sneakers."
        )
    else:
        parts.append("No characters in this picture unless the scene describes them." + (" The Bink mascot must NOT appear in this picture; he is the character in the orange overshirt." if bink_sheet else ""))
    if things:
        parts.append(things)
    if avoid:
        parts.append(f"The previous version of this picture had these mistakes; make sure none of them appear: {avoid}.")
    parts.append(VARIANTS[beat.get("variant_b" if second else "variant", 0) % len(VARIANTS)])
    parts.append(SINGLE_SCENE)
    if parallax:
        parts.append(PARALLAX_DEPTH)
        if beat.get("layers"):
            parts.append(f"Compose these planes in the same single frame: {beat['layers']}. Leave extra image area around the action for camera movement.")
    if shows_people(beat, people):
        parts.append(ANATOMY)
    return " ".join(part for part in parts if part)


def next_midnight_utc() -> datetime:
    now = datetime.now(timezone.utc)
    return (now + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)


# ---------------------------------------------------------------- stages
def stage_script(project_id: str) -> dict:
    config = get_config()
    state = read_state(project_id)
    existing = read_script(project_id)
    if existing:
        return existing
    agent = StoryAgent(config.gemini_api_key, config.gemini_text_model, config.groq_api_key if config.explainer_script_groq_backup else "", config.groq_model,
                       backup_models=split_names(config.explainer_script_models))  # only Gemini writes the script: when all are busy the project pauses and tries again (nothing written so far is lost)
    checkpoint_path = project_dir(project_id) / "script_parts.json"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.is_file() else {}
    source = project_dir(project_id) / "script_source.txt"
    importing = source.is_file()
    tracker = {**(state.get("script_progress") or {}), "done": len(checkpoint.get("sections", {})), "current": ""}
    if tracker["done"]:
        phase, starting = "resume", f"Resuming from {tracker['done']} saved sections."
    elif importing:
        phase, starting = "import", "Reading your script. The narration stays as written."
    elif checkpoint.get("outline"):
        phase, starting = "resume", "Using the saved story outline."
    else:
        phase, starting = "outline", "Building the story outline and opening hook."
    write_state(project_id, stage="script", progress=2, message=starting, script_progress=tracker, script_event=(phase, starting))

    def progress(done: int, total: int, heading: str) -> None:
        if done < tracker["done"]:
            return  # the writer is loading a section it has already saved
        tracker.update(total=total, current=heading[:160])
        action = "Directing" if importing else "Writing"
        message = (f"{action} section {done + 1} of {total} · {tracker['current']}" if heading else "Assembling the completed sections.")
        write_state(project_id, stage="script", progress=2 + round(8 * done / max(total, 1)), message=message, script_progress=tracker,
                    script_event=("section" if heading else "assemble", message))

    def save(parts: dict) -> None:
        checkpoint_path.write_text(json.dumps(parts, ensure_ascii=False), encoding="utf-8")
        sections = parts.get("sections", {})
        done = len(sections)
        if done > tracker["done"]:
            saved = sections.get(str(done), [])
            beats = saved.get("beats", []) if isinstance(saved, dict) else saved
            preview = [beat["text"][:240] for beat in beats[:2] if beat.get("text")]
            tracker.update(done=done, saved_heading=tracker["current"], preview=preview)
            write_state(project_id, stage="script", script_progress=tracker,
                        script_event=("saved", f"Saved section {done} · {tracker['saved_heading']}"))
        elif not done:
            message = "Imported script setting ready." if importing else "Story outline saved."
            write_state(project_id, script_event=("import" if importing else "outline", message))

    if importing:
        script = script_import.build(agent, source.read_text(encoding="utf-8"), state["language"], config.explainer_character_name, progress, checkpoint, save, short=is_short(state), no_character=not channels.has_character(state))
    else:
        analysis_path = project_dir(project_id) / "topic_analysis.json"
        analysis = json.loads(analysis_path.read_text(encoding="utf-8")) if analysis_path.is_file() else None
        commissioned_topic = state["topic"] + (topic_intelligence.writer_brief(analysis) if analysis else "")
        length = 1.0 if is_short(state) else state["minutes"]  # a Short is as long as its story needs (the writer decides)
        script = write_script(agent, commissioned_topic, length, state["language"], config.explainer_character_name, progress, checkpoint, save, short=is_short(state), no_character=not channels.has_character(state))
    script["second_pictures"] = bool(config.explainer_second_pictures)
    write_script_file(project_id, script)
    checkpoint_path.unlink(missing_ok=True)
    write_state(project_id, message="Planning sound cues for the script.", script_event=("sound", "Planning sound cues for the script."))
    try:  # which sounds the story needs, so the page can say which files to download before the video is made
        plan_sounds(project_id, script)
    except Exception:
        pass
    return script


def plan_sounds(project_id: str, script: dict | None = None, force: bool = False) -> list[dict]:
    """The sounds the story needs (made once from the narration; `force` plans again, for example after the lines were edited)."""
    script = script or read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    folder = project_dir(project_id) / "audio"
    if force:
        (folder / foley.PLAN_FILE).unlink(missing_ok=True)
    return foley.plan_for(folder, flat_beats(script), _quick_providers(get_config()))


def stage_cast(project_id: str, script: dict) -> dict:
    """List the people of the story for the script review."""
    config = get_config()
    if not config.explainer_story_cast or "cast" in script:
        return script
    write_state(project_id, stage="script", message="Finding the people of the story", script_event=("cast", "Listing the people in the story."))
    beats = flat_beats(script)
    try:
        found = casting.find_cast(beats, _quick_providers(config))
    except Exception as exc:
        if not script.get("written_cast"):
            write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"The people of the story could not be listed ({str(exc)[:100]}). Press 'Find the characters' to try again."])
            return script
        found = {"people": [], "lines": {}}
    script["cast"] = casting.apply_speaker_hints(casting.apply_written_cast(found, script.get("written_cast", []), beats), beats)
    write_script_file(project_id, script)
    return script


def stage_cast_sheets(project_id: str, script: dict) -> None:
    """Draw missing character references after the script is approved."""
    config = get_config()
    if not config.explainer_story_cast:
        return
    root = project_dir(project_id)
    people = (script.get("cast") or {}).get("people", [])
    missing = [person for person in people if not casting.sheet_path(root, person).is_file()]
    if missing:
        big = state_or_empty(project_id).get("sheet_model_big")  # new projects: the sheets come from the bigger, more detailed model
        model = (config.cloudflare_sheet_model or config.cloudflare_image_model) if big else config.cloudflare_image_model
        client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, model, *casting.SHEET_SIZE)
        for person in missing:
            write_state(project_id, stage="images", message=f"Drawing the character sheet of {person['name']}")
            try:
                client.generate(casting.sheet_prompt(person), casting.sheet_path(root, person), None)
            except ImageQuotaExhausted:
                raise Paused("Cloudflare's free daily limit for pictures is used up, so the character sheets are not drawn yet. Continues by itself after the reset (05:30 India time).", next_midnight_utc())
            except ImageFlagged:
                write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"The character sheet of {person['name']} was blocked by the picture filter. Change the look text and make it again."])


def stage_continuity(project_id: str, script: dict, force: bool = False) -> dict:
    """The story's memory for the pictures (see continuity.py): lasting facts (trapped under a rock until he is freed, wet clothes, night) and the face and body
    of every shown person at every beat. Worked out once; a problem never stops the video (the pictures are then made without it, and the page says so)."""
    config = get_config()
    if not config.explainer_story_continuity:
        return script
    beats = flat_beats(script)
    if (script.get("continuity") and not force) or not continuity.needed(script, beats):
        return script
    write_state(project_id, message="Working out the story continuity (who is where, in what state, with what feeling)",
                script_event=("continuity", "Checking how characters, settings and story details carry across scenes."))
    host = config.explainer_character_name if channels.has_character(state_or_empty(project_id)) else ""
    try:
        script["continuity"] = continuity.build(script, beats, _quick_providers(config), host, config.explainer_character_look)
    except Exception as exc:
        write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"The story continuity could not be worked out ({str(exc)[:100]}); it is tried again on the next run."])
        return script
    write_script_file(project_id, script)
    return script


def stage_review(project_id: str, script: dict, force: bool = False) -> None:
    """A small model marks lines that may be wrong, invented or off the topic. Never stops the video."""
    config = get_config()
    if not config.explainer_script_review:
        return
    try:
        write_state(project_id, stage="script", message="Checking the script (facts, topic, repeated lines)")
        script_review.model_flags(project_dir(project_id), script.get("title", ""), flat_beats(script), _quick_providers(config), force)
    except Exception:
        pass


def stage_preproduction(project_id: str, script: dict, force: bool = False) -> dict:
    """The publication-quality script score and one visual bible are ready before any expensive pictures are made."""
    root = project_dir(project_id)
    providers = _quick_providers(get_config())
    write_state(project_id, stage="script", message="Running the showrunner quality review", script_event=("quality", "Reviewing the script for story quality."))
    report = production_quality.review(root, script, providers, force=force)
    write_state(project_id, stage="script", message="Building the visual bible", script_event=("visuals", "Planning a consistent visual style for the story."))
    production_quality.visual_bible(script, providers)
    write_script_file(project_id, script)
    write_state(project_id, quality_score=report.get("score"), quality_passed=report.get("passed", False))
    return report


def find_characters(project_id: str) -> dict:
    """List the people of the story again (the user asked). Their sheets are drawn by the next run."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    beats = flat_beats(script)
    script["cast"] = casting.apply_speaker_hints(casting.apply_written_cast(casting.find_cast(beats, _quick_providers(get_config())), script.get("written_cast", []), beats), beats)
    script.pop("continuity", None)  # worked out again for the new cast by the next run
    write_script_file(project_id, script)
    for old in (project_dir(project_id) / "characters").glob("*.jpg") if (project_dir(project_id) / "characters").is_dir() else []:
        if old.stem not in {person["id"] for person in script["cast"]["people"]}:
            old.unlink(missing_ok=True)
    return script["cast"]


def update_character(project_id: str, character_id: str, look: str | None = None, new_sheet: bool = False) -> dict:
    """Change the look of a character and/or draw a new sheet (the next run draws it). Pictures that are already made keep the old look until they are made again."""
    script = read_script(project_id)
    people = ((script or {}).get("cast") or {}).get("people", [])
    person = next((item for item in people if item["id"] == character_id), None)
    if script is None or person is None:
        raise IndexError(character_id)
    changed = look is not None and " ".join(look.split()) != person["look"]
    if changed:
        person["look"] = " ".join(look.split())[:400]
    if new_sheet or changed:
        if new_sheet:
            person["variant"] = person.get("variant", 0) + 1
        casting.sheet_path(project_dir(project_id), person).unlink(missing_ok=True)
    write_script_file(project_id, script)
    return person


def set_beat_sounds(project_id: str, number: int, bed: str, sfx: list[str]) -> list[dict]:
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    return foley.set_beat(project_dir(project_id) / "audio", flat_beats(script), number, bed, sfx)


def music_folder(mood: str) -> Path:
    from .music import MOOD_FOLDERS
    folder = Path(get_config().music_dir) / mood
    return folder if folder.is_dir() or mood not in MOOD_FOLDERS else Path(get_config().music_dir) / MOOD_FOLDERS[mood]


def set_music(project_id: str, section: int, track: str | None = None, mood: str | None = None) -> None:
    """The user's music for one part of the story: another mood and/or one chosen track ('' = let the studio pick). Used by the next render."""
    from .formats import MUSIC_MOODS
    from .music import AUDIO_SUFFIXES
    script = read_script(project_id)
    if script is None or not 0 <= section < len(script["sections"]):
        raise IndexError(section)
    choice = dict(read_state(project_id).get("music_choice", {}))
    if mood is not None:
        if mood not in MUSIC_MOODS:
            raise ValueError("Unknown mood")
        if script["sections"][section].get("mood") != mood:
            script["sections"][section]["mood"] = mood
            write_script_file(project_id, script)
            choice.pop(str(section), None)  # a track of the old mood does not fit the new one
    if track is not None:
        if track == "":
            choice.pop(str(section), None)
        else:
            path = music_folder(script["sections"][section].get("mood") or script.get("mood") or "calm") / Path(track).name
            if not path.is_file() or path.suffix.lower() not in AUDIO_SUFFIXES:
                raise ValueError("That track is not in the folder of this mood")
            choice[str(section)] = path.name
    write_state(project_id, music_choice=choice)


def stock_dir(project_id: str) -> Path:
    return project_dir(project_id) / "stock"


STOCK_KINDS = ("stock", "diagram")  # a beat shown on the studio TV: a real video clip (.mp4) or a real drawing or diagram (.jpg)


def stock_file(project_id: str, number: int) -> Path | None:
    for suffix in (".mp4", ".jpg"):
        path = stock_dir(project_id) / f"beat_{number:03d}{suffix}"
        if path.is_file():
            return path
    return None


def stock_info(project_id: str, number: int) -> dict | None:
    file = stock_file(project_id, number)
    if file is None:
        return None
    path = file.with_suffix(".json")
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def check_gemini_key(config) -> str:
    """The Gemini key the picture checks may use: empty (Groq checks alone) unless EXPLAINER_CHECK_USE_GEMINI is on."""
    return config.gemini_api_key if config.explainer_check_use_gemini else ""


def collage_asker():
    """A function that asks Gemini whether a picture is a collage of several pictures (the small Groq checker cannot see that), or None without a Gemini key or when it is switched off."""
    config = get_config()
    if not (config.explainer_collage_check and config.gemini_api_key):
        return None
    models = config.explainer_check_models or config.explainer_check_model or config.gemini_text_model
    return lambda picture: picture_check.ask_collage(picture, config.gemini_api_key, models)


def sheet_namer():
    """The free vision model that names the drawings of a character sheet once (which face, which pose), or None without a key."""
    config = get_config()
    if not (check_gemini_key(config) or config.groq_api_key):
        return None
    models = config.explainer_check_models or config.explainer_check_model or config.gemini_text_model
    return lambda picture, prompt: picture_check.ask_vision(picture, prompt, check_gemini_key(config), models, config.groq_api_key, config.explainer_check_groq_model)


def _quick_providers(config) -> Providers:
    """For one-line helper questions: Groq answers in a second or two; Gemini is used only when there is no Groq key (it can take minutes when it is busy)."""
    return Providers("", "", "" if config.groq_api_key else config.gemini_api_key, config.gemini_text_model, config.groq_api_key, config.groq_model)


def alternative_queries(query: str, kind: str) -> list[str]:
    """Up to 4 other plain English ways to search a free stock site for the same thing (the first search found nothing)."""
    from pydantic import BaseModel

    class Other(BaseModel):
        queries: list[str] = []

    config = get_config()
    words = [word for word in re.sub(r"[^\w\s]", " ", query.lower()).split() if word]
    fallback = [" ".join(words[-2:]), words[-1]] if len(words) > 1 else []
    try:
        providers = _quick_providers(config)
        from .llm import ask_json
        raw = ask_json(providers, f"A stock {kind} search for \"{query}\" found nothing. Give 4 other searches of 1 to 3 very common English words that would find a similar, visually fitting {kind} "
                       "(synonyms, a more general scene, simpler words, no brand names, no people's names).", query, Other.model_json_schema())
        found = [re.sub(r"[^\w\s]", " ", item).strip().lower() for item in Other.model_validate_json(raw).queries]
    except Exception:
        found = []
    return [item for item in dict.fromkeys([*found, *fallback]) if item and item != query.lower()][:4]


YOUTUBE_LIBRARY = {  # what to pick in YouTube Studio > Audio library so the track suits the mood (the filters are real; track names change over time)
    "calm": {"mood": "Calm", "genre": "Ambient or Cinematic", "feel": "slow, soft piano or pads, no drums"},
    "light": {"mood": "Happy or Bright", "genre": "Pop or Dance & Electronic", "feel": "playful, light, small beat"},
    "dark": {"mood": "Dark", "genre": "Cinematic or Ambient", "feel": "low, tense, slow drone or strings"},
    "horror": {"mood": "Dark (and Dramatic)", "genre": "Cinematic", "feel": "creepy, sparse, suspense"},
    "epic": {"mood": "Dramatic or Inspirational", "genre": "Cinematic", "feel": "big, rising, slow orchestral drums"},
}
MUSIC_WANT = 4  # tracks per mood folder, so two videos in a row do not use the same song


def music_needs(project_id: str) -> dict:
    """Which moods this video uses, how many tracks the music folder has for each, and what to download from the YouTube Audio Library where it is thin."""
    from .music import AUDIO_SUFFIXES, MOOD_FOLDERS
    config = get_config()
    script = read_script(project_id) or {"sections": []}
    wanted: dict[str, int] = {}
    for section in script["sections"]:
        mood = section.get("mood") or script.get("mood") or config.explainer_music
        mood = "calm" if mood == "warm" else mood
        wanted[mood] = wanted.get(mood, 0) + 1
    used_file = project_dir(project_id) / "audio" / "music_used.json"
    used = json.loads(used_file.read_text(encoding="utf-8")) if used_file.is_file() else []
    moods = []
    for mood, sections in wanted.items():
        folder = Path(config.music_dir) / mood
        if not folder.is_dir() and mood in MOOD_FOLDERS:
            folder = Path(config.music_dir) / MOOD_FOLDERS[mood]
        have = sorted(path.name for path in folder.iterdir() if path.suffix.lower() in AUDIO_SUFFIXES) if folder.is_dir() else []
        moods.append({"mood": mood, "sections": sections, "folder": f"assets/music/{folder.name}", "have": len(have), "need_more": max(0, MUSIC_WANT - len(have)),
                      "youtube": YOUTUBE_LIBRARY.get(mood, YOUTUBE_LIBRARY["calm"]), "attribution": "In the Audio library filter choose 'Attribution not required' so no credit line is needed."})
    from .music import AUDIO_SUFFIXES as SUFFIXES
    choice = read_state(project_id).get("music_choice", {})
    parts = []
    for index, section in enumerate(script["sections"]):
        mood = section.get("mood") or script.get("mood") or config.explainer_music
        mood = "calm" if mood == "warm" else mood
        folder = music_folder(mood)
        options = sorted(path.name for path in folder.iterdir() if path.suffix.lower() in SUFFIXES) if folder.is_dir() else []
        parts.append({"index": index, "heading": section.get("heading", ""), "mood": mood, "track": choice.get(str(index), "") if choice.get(str(index), "") in options else "", "options": options})
    foley.ensure_folders(Path(config.sfx_dir))
    plan_file = project_dir(project_id) / "audio" / foley.PLAN_FILE
    plan = json.loads(plan_file.read_text(encoding="utf-8"))["beats"] if plan_file.is_file() else None
    sounds = foley.needs(plan, Path(config.sfx_dir)) if plan is not None else []
    return {"moods": moods, "used": [Path(name).stem for name in used], "sounds": sounds, "sounds_planned": plan is not None, "synth": config.explainer_synth_sfx, "parts": parts,
            "all_sounds": {"beds": list(foley.BEDS), "singles": list(foley.ONESHOTS)}, "all_moods": sorted(set(YOUTUBE_LIBRARY))}


def _fetch_real(project_id: str, number: int, query: str, diagram: bool, pick: int = 0) -> tuple[dict | None, str, str]:
    """One beat's real diagram or clip: the words of the script first, then up to 4 other common ways to search. Returns (info, words that worked, the last problem as plain words)."""
    config = get_config()
    folder = stock_dir(project_id)
    folder.mkdir(exist_ok=True)
    problem = ""
    if not (config.explainer_reference_images if diagram else config.explainer_stock_video and config.stock_clips_configured):
        return None, query, "this kind of real picture is switched off or no eligible source is configured"
    def queries():
        yield query
        if query:
            yield from (words for words in dict.fromkeys(alternative_queries(query, "diagram" if diagram else "video clip"))
                        if words.casefold() != query.casefold())

    for words in queries():
        try:
            if diagram:
                info = reference_image.fetch(words, folder / f"beat_{number:03d}.jpg", config.ffmpeg_executable, skip=pick,
                                             pixabay_key=config.pixabay_api_key.strip(), licenses=config.media_licenses,
                                             wikimedia=config.wikimedia_enabled, openverse=config.openverse_enabled)
            else:
                info = _fetch_stock_clip(config, words, folder / f"beat_{number:03d}.mp4", pick)
        except Exception as exc:  # no network, a site that is down: the next search words (and the next site) get their turn
            problem = str(exc)[:80]
            continue
        if info:
            return info, words, ""
    return None, query, problem or "nothing fitting was found"


def _fetch_stock_clip(config, query: str, destination: Path, pick: int = 0) -> dict | None:
    return stock_video.fetch(config.pixabay_api_key.strip() if "pixabay" in config.media_licenses else "",
                             query, destination, 6.5, config.ffmpeg_executable, skip=pick,
                             coverr_key=config.coverr_api_key.strip() if "coverr" in config.media_licenses else "")


def stage_stock(project_id: str, script: dict) -> dict:
    """Get the real clip or real diagram of every TV beat. A beat that cannot get one (nothing good found, no key, no network) becomes a normal picture beat, so nothing blocks the video.
    The wish is kept in the beat (`stock_lost`), so the page offers a 'Try again' button for it."""
    wanted = [beat for beat in flat_beats(script) if beat.get("media") in STOCK_KINDS]
    if not wanted:
        return script
    warnings: list[str] = []
    for done, beat in enumerate(wanted):
        number = beat["number"]
        if stock_file(project_id, number) is not None:
            continue
        diagram = beat["media"] == "diagram"
        write_state(project_id, stage="images", message=f"Finding real {'diagrams' if diagram else 'video clips'} ({done + 1} of {len(wanted)})")
        info, words, problem = _fetch_real(project_id, number, beat["stock_query"], diagram, _beat(script, number).get("stock_pick", 0))
        if info:
            _beat(script, number)["stock_query"] = words
            continue
        _beat(script, number).update({"media": "image", "stock_query": "", "stock_lost": {"kind": "diagram" if diagram else "video", "query": beat["stock_query"]}})
        warnings.append(f"Beat {number}: the real {'diagram' if diagram else 'video clip'} for \"{beat['stock_query']}\" was not found ({problem}), so it has a picture for now. Press 'Try the real {'diagram' if diagram else 'clip'} again' on that beat.")
    write_script_file(project_id, script)
    if warnings:
        write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), *warnings])
    return script


def _wish_for(beat: dict, kind: str) -> str:
    """Search words for a beat that lost its wish (an older project): the model reads the beat's line and says what to search for."""
    from pydantic import BaseModel

    class Wish(BaseModel):
        query: str = ""

    config = get_config()
    try:
        from .llm import ask_json
        providers = _quick_providers(config)
        raw = ask_json(providers, f"Give the best 1 to 3 plain English words to search a free site for a real {'diagram or drawing' if kind == 'diagram' else 'stock video clip'} that fits this line of a video narration. No people's names.", beat.get("text", ""), Wish.model_json_schema())
        words = re.sub(r"[^\w\s]", " ", Wish.model_validate_json(raw).query).strip().lower()
    except Exception:
        words = ""
    if words:
        return words
    letters = [word for word in re.sub(r"[^a-zA-Z\s]", " ", beat.get("image_prompt", "")).lower().split() if len(word) > 3]
    return " ".join(letters[:2]) or "science"


def lost_kinds(state: dict) -> dict[int, str]:
    """beat number -> 'diagram' or 'video' for beats the page warned about (also in projects made before `stock_lost` existed)."""
    return {int(m.group(1)): ("diagram" if "diagram" in m.group(0) else "video") for text in state.get("warnings", []) if (m := re.match(r"Beat (\d+): .*?(diagram|clip)", text))}


def retry_real(project_id: str, number: int | None = None, own_words: str = "") -> dict:
    """Try again to find the real diagram / clip of beats that got a picture only because the search failed (one beat, or all of them).
    Returns {"found": [numbers], "failed": {number: why}}. Everything that works is used at once; the rest keeps its picture."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    state = read_state(project_id)
    lost_by_warning = lost_kinds(state)
    found, failed = [], {}
    for beat in flat_beats(script):
        n = beat["number"]
        if number is not None and n != number:
            continue
        lost = beat.get("stock_lost") or ({"kind": lost_by_warning[n], "query": ""} if n in lost_by_warning and beat.get("media") == "image" else None)
        if not lost:
            continue
        kind = lost["kind"]
        ready = stock_info(project_id, n) if stock_file(project_id, n) is not None and not own_words else None  # found by an earlier try that was interrupted
        if ready:
            info, words, problem = ready, ready.get("query", ""), ""
            query = words
        else:
            query = re.sub(r"\s+", " ", own_words).strip()[:60] or lost.get("query") or _wish_for(beat, kind)
            info, words, problem = _fetch_real(project_id, n, query, kind == "diagram", beat.get("stock_pick", 0))
        if not info:
            failed[n] = problem
            _beat(script, n)["stock_lost"] = {"kind": kind, "query": query}
            write_script_file(project_id, script)
            continue
        _beat(script, n).update({"media": "diagram" if kind == "diagram" else "stock", "stock_query": words})
        _beat(script, n).pop("stock_lost", None)
        write_script_file(project_id, script)  # saved beat by beat, so nothing is lost when the page is closed in between
        found.append(n)
    if found:
        (project_dir(project_id) / "final.mp4").unlink(missing_ok=True)
        keep = [text for text in state.get("warnings", []) if not (m := re.match(r"Beat (\d+):", text)) or int(m.group(1)) not in found]
        write_state(project_id, warnings=keep)
    return {"found": found, "failed": failed}


BINK_SHEET_PROMPT = (
    "A professional character model sheet for an animated film, in exactly the same cartoon style as input image 0, on a plain light grey background. "
    "It shows ONE and the same character from input image 0 many times, identical shape, colours and face in every drawing ({look}). "
    "His face, three-shape black hair quiff, warm-brown skin, orange overshirt, cream spark-emblem T-shirt, navy trousers and cream sneakers are ALWAYS exactly as in input image 0. "
    "Arranged in two neat rows of full-body drawings with space between: "
    "TOP ROW: front view, three-quarter view, side view, back view, happy with a big smile, sad, scared, shocked with an open mouth. "
    "BOTTOM ROW: walking, running, sitting, pointing at something, waving, thinking with a hand on the chin, jumping with joy, curious and leaning forward. "
    "No text, no labels, no letters, no numbers, no logos, no watermark."
)


def _bink_library() -> BinkAssetLibrary | None:
    config = get_config()
    manifest = Path(config.explainer_character_manifest)
    root = Path(config.explainer_character_root)
    if not manifest.is_file():
        return None
    try:
        return BinkAssetLibrary(root, manifest)
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None


def bink_pose(note: str, emotion: str = "", situation: str = "") -> Path | None:
    """Choose Bink's best available full-body reference from action, emotion and situation."""
    config = get_config()
    folder = Path(config.explainer_character_poses)
    library = _bink_library()
    canonical_folder = Path(config.explainer_character_root) / "poses"
    if library and folder.resolve() == canonical_folder.resolve():
        choice = library.select(note, emotion, situation)
        if choice:
            return choice.path

    # Tests and explicit deployments may override only the pose directory.
    if library:
        candidates = []
        for pose in library.data.get("poses", []):
            path = folder / f"{pose['name']}.png"
            score = pose_score(pose, note, emotion, situation)
            if score and path.is_file():
                candidates.append((score, pose["name"], path))
        if candidates:
            return max(candidates)[2]
    clean = Path(config.explainer_character_clean)
    return clean if clean.is_file() else (Path(config.explainer_character_image) if Path(config.explainer_character_image).is_file() else None)


def bink_overlay(note: str, emotion: str = "", situation: str = "") -> Path | None:
    """Choose the matching transparent overlay for stock-video studio shots."""
    library = _bink_library()
    if not library:
        return None
    choice = library.select(note, emotion, situation, overlay=True)
    return choice.path if choice else None


def ensure_bink_poses(project_id: str) -> None:
    """BINK's pose library (made once for all videos, from his clean picture, with the normal picture model: a pose change of one character is an easy edit)."""
    config = get_config()
    clean = Path(config.explainer_character_clean)
    folder = Path(config.explainer_character_poses)
    library = _bink_library()
    specs = library.data.get("poses", []) if library else []
    missing = [pose for pose in specs if pose["name"] != "presenting" and not (folder / f"{pose['name']}.png").is_file()]
    if not clean.is_file() or not missing:
        return
    folder.mkdir(parents=True, exist_ok=True)
    client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_image_model, 768, 768)
    for pose in missing:
        name = pose["name"]
        write_state(project_id, stage="images", message=f"Drawing {config.explainer_character_name} {name} (his pose library, once for all videos)")
        prompt = (f"The same cartoon character as in input image 0, with exactly the same look ({config.explainer_character_look}; preserve his face, hair, outfit, colours and proportions). "
                  f"Now he is {pose['description']}. He is alone, full body, centred, on the same plain light cream background. Only ONE character. No text, no letters, no frame, no panels.")
        try:
            client.generate(prompt, folder / f"{name}.png", clean)
        except ImageQuotaExhausted:
            raise Paused("Cloudflare's free daily limit for pictures is used up, so BINK's poses are not drawn yet. Continues by itself after the reset (05:30 India time).", next_midnight_utc())
        except ImageFlagged:
            continue


def ensure_bink_sheet(project_id: str) -> Path | None:
    """BINK's model sheet (made once, from his reference picture, with the bigger picture model). None when it cannot be made (then the reference picture is used)."""
    config = get_config()
    sheet = Path(config.explainer_character_sheet)
    if sheet.is_file():
        return sheet
    reference = Path(config.explainer_character_image)
    if not reference.is_file():
        return None
    write_state(project_id, stage="images", message=f"Drawing the model sheet of {config.explainer_character_name} (once for all videos)")
    client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_sheet_model or config.cloudflare_image_model, *casting.SHEET_SIZE)
    try:
        sheet.parent.mkdir(parents=True, exist_ok=True)
        client.generate(BINK_SHEET_PROMPT.format(look=config.explainer_character_look), sheet, reference)
    except ImageQuotaExhausted:
        raise Paused("Cloudflare's free daily limit for pictures is used up, so the model sheet is not drawn yet. Continues by itself after the reset (05:30 India time).", next_midnight_utc())
    except ImageFlagged:
        return None
    return sheet if sheet.is_file() else None


def stage_objects(project_id: str, script: dict) -> None:
    """Every recurring object of the story gets its object model sheet (from its real photo when the script names one)."""
    config = get_config()
    root = project_dir(project_id)
    missing = [item for item in script.get("objects", []) if not subjects.sheet_path(root, item).is_file()]
    if not missing:
        return
    client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_sheet_model or config.cloudflare_image_model, *casting.SHEET_SIZE)
    for item in missing:
        write_state(project_id, stage="images", message=f"Drawing the reference sheet of {item['name']}")
        photo = subjects.fetch_photo(root, item)
        try:
            client.generate(subjects.sheet_prompt(item, photo is not None), subjects.sheet_path(root, item), photo)
        except ImageQuotaExhausted:
            raise Paused("Cloudflare's free daily limit for pictures is used up, so the object sheets are not drawn yet. Continues by itself after the reset (05:30 India time).", next_midnight_utc())
        except ImageFlagged:
            write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"The reference sheet of {item['name']} was blocked by the picture filter."])


def check_items(project_id: str, script: dict) -> list:
    """One strict-check item per beat: its wide and close pictures, what they must show, and the reference sheets of who and what is in them."""
    config = get_config()
    root = project_dir(project_id)
    clean = Path(config.explainer_character_clean)
    bink_ref = clean if clean.is_file() else Path(config.explainer_character_image)  # the checker compares with his one true look, never with a drawn sheet
    items = []
    for beat in flat_beats(script):
        if beat.get("media") in STOCK_KINDS:
            continue
        names = [image_name(slot) for slot in (beat["number"], beat["number"] + SECOND) if (slot < SECOND or script.get("second_pictures"))]
        references = []
        extra = ""
        if beat.get("bink", "none") != "none" and bink_ref.is_file():
            references.append(picture_check.Reference(config.explainer_character_name, bink_ref))
            extra = (f"The young cartoon host {config.explainer_character_name} must appear exactly once and look like REFERENCE {config.explainer_character_name}. "
                     "Keep his warm-brown face, three-shape black hair quiff, orange overshirt, cream spark-emblem T-shirt, navy trousers and cream sneakers. "
                     "Scene lighting may shift the colours slightly, and his selected pose and expression should follow the scene. "
                     f"He does: {beat['bink']}.\n")
        else:
            extra = f"The orange-overshirt cartoon host {config.explainer_character_name} must NOT appear in this picture.\n"
        shown = casting.people_in_picture(script, beat)
        for person in shown:
            if casting.sheet_path(root, person).is_file():
                references.append(picture_check.Reference(person["name"], casting.sheet_path(root, person)))
        extra += visual_themes.check_text(project_theme(read_state(project_id)))
        if layer_view(project_id, beat["number"]):
            extra += picture_check.LAYERED_NOTE  # made in layers: the strict check also looks for pasted-looking cut-outs
        extra += continuity.check_part(script, beat["number"], [person["name"] for person in shown] + ([config.explainer_character_name] if beat.get("bink", "none") != "none" else []))
        for item in subjects.objects_in_picture(script, beat):
            if subjects.sheet_path(root, item).is_file():
                references.append(picture_check.Reference(item["name"], subjects.sheet_path(root, item)))
                extra += f"The {item['name']} must have exactly the shape of REFERENCE {item['name']}.\n"
        expected = " ".join(filter(None, [beat.get("picture", ""), beat["image_prompt"]]))
        items.append(picture_check.BeatItem(names=names, expected=expected, references=references[:4], extra=extra))
    return items


def check_real(project_id: str, script: dict) -> list[int]:
    """The real diagrams and clips are looked at too: one that does not show what its beat needs becomes a cartoon picture. Returns the beats changed."""
    config = get_config()
    root = project_dir(project_id)
    data = picture_check._read(root)
    changed = []
    for beat in flat_beats(script):
        if beat.get("media") not in STOCK_KINDS:
            continue
        clip = stock_file(project_id, beat["number"])
        if clip is None or f"real_{clip.name}" in data["results"]:
            continue
        if (stock_info(project_id, beat["number"]) or {}).get("source") == "coverr":
            continue  # Keep Coverr downloads local; the existing studio preview is the review step.
        problem = picture_check.judge_real(clip, f"{beat.get('stock_query', '')}: {beat['image_prompt']}", root, config.ffmpeg_executable, check_gemini_key(config),
                                           config.explainer_check_model or config.explainer_check_models or config.gemini_text_model, config.groq_api_key, config.explainer_check_groq_model)
        data["results"][f"real_{clip.name}"] = problem
        picture_check._write(root, data)
        if problem:
            stock_to_picture(project_id, beat["number"])
            changed.append(beat["number"])
    return changed


# ---------------------------------------------------------------- scenes made in separate layers (Bink channel)
def layered_scenes(project_id: str) -> bool:
    """Whether this video's pictures are made layer by layer (background / figure / near layer): the project's own choice, else the Bink channel (not Bink AI)."""
    state = state_or_empty(project_id)
    own = state.get("layered_scenes")
    return bool(own) if own is not None else bool(get_config().explainer_layered_scenes and channels.channel_of(state) == "bink")


class _ReferenceFigure:
    """Draws the figure of a scene alone with the character's reference pictures (Bink's pose, the story's cast sheets): same interface as layer_studio.Schnell."""

    def __init__(self, client: CloudflareImages, references: list[Path], folder: Path, tag: str) -> None:
        self.client, self.references, self.folder, self.tag = client, references, folder, tag

    def square(self, prompt: str, seed: int | None = None):
        import cv2

        tmp = self.folder / f"_figure_{self.tag}.jpg"
        try:
            self.client.generate(prompt + " The figure looks exactly like the character in input image 0.", tmp, self.references[0], *([self.references[1:]] if len(self.references) > 1 else []))
            picture = cv2.imread(str(tmp), cv2.IMREAD_COLOR)
        finally:
            tmp.unlink(missing_ok=True)
        if picture is None:
            raise RuntimeError("the figure picture could not be read")
        return picture


def layer_look(look_style: str) -> str:
    """The style text of a look without its 'wide composition / one picture' tail (a figure alone on white and a layer are not wide scenes)."""
    return look_style.split(" Every picture")[0].strip() or look_style


def make_layered_picture(project_id: str, root: Path, slot: int, beat: dict, look_style: str, short: bool, schnell, figure_client, with_host: bool, has_cast: bool) -> None:
    """One scene in separate layers: plates under parallax/<picture>/ and the composite as the picture itself. May raise ImageQuotaExhausted / ImageFlagged like any picture."""
    config = get_config()
    look = layer_look(look_style)
    width, height = (1080, 1920) if short else (1920, 1080)
    plan = layer_studio.decompose(_quick_providers(config), beat, look)
    first = plan.figures[0] if plan.figures else None
    if with_host:  # Bink is the first figure (the one drawn with his reference picture), in the place the planner gave to its main figure
        host = layer_studio.Figure(what=f"{config.explainer_character_name}, {config.explainer_character_look}", side=first.side if first else "center", size=first.size if first else 0.6, depth=first.depth if first else 0.48)
        replaces = first is not None and config.explainer_character_name.lower() in first.what.lower()
        plan.figures = [host, *plan.figures[1 if replaces else 0:]][:layer_studio.MAX_FIGURES]
    elif has_cast and not plan.figures:
        plan.figures = [layer_studio.Figure(what=str(beat.get("image_prompt", ""))[:300])]
    try:
        layer_studio.make_scene(root, slot, plan, look, schnell, width, height, subject_client=figure_client)
    except ImageFlagged:
        if not plan.figures:
            raise
        plan.figures = []  # the filter dislikes a figure: the place alone is made (never a look-alike)
        layer_studio.make_scene(root, slot, plan, look, schnell, width, height)


def layer_view(project_id: str, number: int) -> list[dict]:
    """The separate layers of a beat's picture, far to near: [{'id', 'name', 'depth', 'version'}] (empty when it was not made in layers), for the scene inspector."""
    from . import parallax_plan

    image = project_dir(project_id) / "images" / image_name(number)
    folder = image.parent.parent / "parallax" / image.stem
    return [{"id": Path(row["file"]).stem, "name": row["name"], "depth": row["depth"], "version": int((folder / row["file"]).stat().st_mtime)} for row in parallax_plan.plate_manifest(image)]


def drop_plates(root: Path, name: str) -> None:
    """The layers of a picture that is replaced or removed (they would not fit the new picture)."""
    shutil.rmtree(root / "parallax" / Path(name).stem, ignore_errors=True)


def stage_images(project_id: str, script: dict) -> None:
    config = get_config()
    root = project_dir(project_id)
    script = stage_stock(project_id, script)
    folder = root / "images"
    folder.mkdir(exist_ok=True)
    beats = flat_beats(script)
    reference = Path(config.explainer_character_image)
    if not reference.is_file():
        if any(beat["bink"] != "none" for beat in beats):
            raise RuntimeError(f"The character picture is missing: {reference}. Put a clear picture of {config.explainer_character_name} there.")
        reference = None
    reference_picture = reference
    short = is_short(state_or_empty(project_id))
    look_style = visual_themes.style_text(project_theme(state_or_empty(project_id)), short)  # the look the owner chose for this video ('' = the old default style)
    width, height = generation_size(state_or_empty(project_id))
    client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_image_model, width, height)
    strict = bool(state_or_empty(project_id).get("strict_pictures"))  # projects made since the strict picture check: BINK's model sheet, object sheets, mistakes to avoid
    bink_sheet = None  # (his model sheet is only for people to look at: a picture model would copy all its drawings into the scene)
    if strict and reference and any(beat["bink"] != "none" for beat in beats):
        with _shared_poses_lock:
            ensure_bink_poses(project_id)
        bink_sheet = bink_pose("")  # marks that BINK comes from a single clean picture of him
    if strict:
        stage_objects(project_id, script)
    avoid = picture_check.last_problems(root)  # what was wrong with the last version of a picture (your Fix note, or an older check): the new one avoids it
    layered = layered_scenes(project_id)
    schnell = layer_studio.Schnell(config.cloudflare_account_id, config.cloudflare_api_token) if layered else None
    namer = sheet_namer()
    for person in (script.get("cast") or {}).get("people", []):  # every sheet's drawings are cut and named once, before the pictures need them
        casting.sheet_parts(root, person, namer)
    slots = picture_slots(script, beats)
    todo = [(slot, beat) for slot, beat in slots if not (folder / image_name(slot)).is_file()]
    total = len(slots)
    done = total - len(todo)
    write_state(project_id, stage="images", progress=10 + round(45 * done / total), message=f"Pictures {done} of {total}", images={"done": done, "total": total})
    quota = threading.Event()
    errors: list[str] = []
    blocked: list[int] = []

    def work(slot: int, beat: dict) -> None:
        if quota.is_set():
            return
        second = slot >= SECOND
        people = casting.people_in_picture(script, beat)  # the story's people this picture shows: ONE drawing of each is sent as a reference (a whole sheet would be copied)
        close_up = is_fear_moment(beat, "x" if people else "") or bool(re.search(r"close[- ]?up|closeup|face fills|portrait", beat.get("image_prompt", ""), re.I))
        sheets = [ref for ref in (casting.pick_reference(root, person, continuity.face_of(script, beat["number"], person["name"]) or beat.get("delivery", ""),
                                                         continuity.body_of(script, beat["number"], person["name"]) or beat.get("image_prompt", ""), close_up, namer)
                                  for person in people) if ref]  # the drawing of the sheet this moment needs: the frightened face, the kneeling body, else the front view
        people_text = casting.prompt_part(people, bool(sheets))
        with_host = beat["bink"] != "none"
        story = continuity.prompt_part(script, beat["number"], [person["name"] for person in people] + ([config.explainer_character_name] if with_host else []))
        host_face = continuity.face_of(script, beat["number"], config.explainer_character_name) if with_host else ""
        things = subjects.objects_in_picture(script, beat) if strict else []
        thing_sheets = [view for view in (subjects.single_view(root, item) for item in things) if view]  # one cut-out view each: a sheet of four views would put four objects in the scene
        pose = (bink_pose(beat["bink"], host_face or beat.get("delivery", ""), beat.get("image_prompt", "")) if strict else None) or reference_picture  # his pose picture with the feeling of this moment
        bink_refs = [pose] if beat["bink"] != "none" and pose else []  # ONE picture of him, in the pose this scene needs (the model copies what it is given)
        sheets = (sheets + thing_sheets)[:max(0, 4 - len(bink_refs) - second)]  # four references at most, counting BINK's and the wide picture of a close shot
        if layered and not second:  # Bink channel: the scene in separate layers (the figure with its reference pictures, the place alone)
            refs_for_figure = [*bink_refs, *sheets]
            make_layered_picture(project_id, root, slot, beat, look_style, short, schnell,
                                 _ReferenceFigure(client, refs_for_figure, folder, str(slot)) if refs_for_figure else None, with_host, bool(people))
            return
        prompt = build_image_prompt(beat, script["setting"], config.explainer_character_look, second, people_text, production_quality.bible_prompt(script), short,
                                    bink_sheet=bool(bink_sheet), things=subjects.prompt_part(things, bool(thing_sheets)), avoid=avoid.get(image_name(slot), ""), story=story, parallax=not second and wants_depth(project_id, beat, script["setting"]), style=look_style)
        target = folder / image_name(slot)
        with_bink = beat["bink"] != "none"
        master = folder / image_name(beat["number"])
        try:
            if second and master.is_file():
                # The close shot is derived from the approved scene keyframe.  Character sheets remain additional identity references.
                refs = [*bink_refs, *sheets]
                client.generate(prompt + " Keep the same location, people, clothes, props, weather and lighting as input image 0.", target, master, refs)
            else:
                refs = [*bink_refs, *sheets]
                client.generate(prompt, target, refs[0] if refs else None, *([refs[1:]] if len(refs) > 1 else []))
        except ImageFlagged:
            if not with_bink:
                raise
            # the filter dislikes this picture with the character: make the scene without him (never a look-alike, which would not match the other pictures)
            fallback_prompt = build_image_prompt({**beat, "bink": "none"}, script["setting"], config.explainer_character_look, second, people_text, production_quality.bible_prompt(script), short,
                                                 story=continuity.prompt_part(script, beat["number"], [person["name"] for person in people]), parallax=not second and wants_depth(project_id, beat, script["setting"]), style=look_style)
            if second and master.is_file():
                client.generate(fallback_prompt + " Keep the same scene continuity as input image 0.", target, master, sheets)
            else:
                client.generate(fallback_prompt, target, sheets[0] if sheets else None, *([sheets[1:]] if sheets else []))

    def limited_work(slot: int, beat: dict) -> None:
        with _image_slots:
            work(slot, beat)

    # Wide master keyframes must finish before their derived close shots start.
    for batch in ([item for item in todo if item[0] < SECOND], [item for item in todo if item[0] >= SECOND]):
        with ThreadPoolExecutor(max_workers=IMAGE_WORKERS) as pool:
            futures = {pool.submit(limited_work, slot, beat): slot for slot, beat in batch}
            for future in as_completed(futures):
                slot = futures[future]
                try:
                    future.result()
                except ImageQuotaExhausted:
                    quota.set()
                    continue
                except ImageFlagged:
                    blocked.append(slot)
                    continue
                except Exception as exc:
                    errors.append(f"picture {slot}: {exc}")
                    continue
                if (folder / image_name(slot)).is_file():
                    done += 1
                    write_state(project_id, progress=10 + round(45 * done / total), message=f"Pictures {done} of {total}", images={"done": done, "total": total})
        if quota.is_set() or errors:
            break
    if quota.is_set():
        raise Paused(f"Cloudflare's free daily limit for pictures is used up ({done} of {total} made). Continues by itself after the reset (05:30 India time).", next_midnight_utc())
    if errors:
        raise RuntimeError("Some pictures could not be made: " + "; ".join(errors[:5]))
    if blocked:  # the filter would not let these through: a neighbouring picture stands in, and the page says so (edit the picture's text to make a new one)
        numbers = sorted(blocked)
        have = [slot for slot, _ in slots]
        for number in numbers:
            neighbours = sorted((n for n in have if (folder / image_name(n)).is_file()), key=lambda n: abs(beat_of(n) - beat_of(number)) * 2 + (1 if (n >= SECOND) != (number >= SECOND) else 0))
            if not neighbours:
                raise RuntimeError("Cloudflare's safety filter blocked every picture; try a different topic")
            shutil.copyfile(folder / image_name(neighbours[0]), folder / image_name(number))
            drop_plates(root, image_name(number))
        write_state(project_id, warnings=[f"Picture {beat_of(n)}{' (close shot)' if n >= SECOND else ''} was blocked by Cloudflare's safety filter, so a picture next to it is used. Change that beat's picture text to make a new one." for n in numbers])


def stage_check(project_id: str, script: dict) -> None:
    """Gemini looks at the cartoon pictures that were not checked yet. A clearly broken one is made again once (a different look); one that is still broken stays flagged on the page.
    The checker never blocks the video: if Gemini is busy or has no quota, the pictures are simply not checked this time."""
    config = get_config()
    if not (config.explainer_picture_check and (check_gemini_key(config) or config.groq_api_key)):
        return
    if state_or_empty(project_id).get("strict_pictures"):
        return strict_check(project_id, script)
    root = project_dir(project_id)
    slots = picture_slots(script, flat_beats(script))
    names = [image_name(slot) for slot, _ in slots]
    expected = {image_name(slot): beat["image_prompt"] for slot, beat in slots}  # what each picture should show, so one that shows something else is flagged
    for round_number in range(2):
        write_state(project_id, stage="images", message="Checking the pictures for glitches" + (" (again)" if round_number else ""))
        try:
            redo, flagged = picture_check.review(root, names, config.ffmpeg_executable, Path(config.fonts_dir), check_gemini_key(config), config.explainer_check_model or config.gemini_text_model,
                                                 config.groq_api_key, config.explainer_check_groq_model, expected)
        except Exception as exc:  # the checker must never stop a video
            write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"The picture check was skipped ({str(exc)[:80]})."])
            return
        if not redo:
            return
        write_state(project_id, message=f"Making {len(redo)} glitchy picture{'s' if len(redo) != 1 else ''} again")
        for name in redo:
            slot = int(name[5:-4])
            beat = _beat(script, beat_of(slot))
            key = "variant_b" if slot >= SECOND else "variant"
            beat[key] = beat.get(key, 0) + 1
            (root / "images" / name).unlink(missing_ok=True)
        write_script_file(project_id, script)
        stage_images(project_id, script)  # makes only the missing ones (a quota pause stops here and the video continues tomorrow)


CHECK_GROUP = 6  # beats per group: about a dozen pictures are checked, remade and checked again before the next group
CHECK_WORKERS = 3  # beats checked at the same time (each checker model has its own free quota)


def strict_check(project_id: str, script: dict) -> None:
    """The pictures are checked one beat after the other, in order (wide and close together, with the reference sheets). A beat with a problem is made again
    AT ONCE and checked again, up to EXPLAINER_CHECK_RETRIES times, before the next beat; a beat that passed (or is flagged for you) is never looked at again.
    When nobody can check, the project waits and tries again from the same beat: it never goes on unchecked."""
    config = get_config()
    root = project_dir(project_id)
    model = config.explainer_check_model or config.explainer_check_models or config.gemini_text_model  # one model, or a comma list of them (tried in order)
    unfinished = Paused("The picture checker (Groq) is busy right now, so not every picture is checked yet. The check goes on by itself in about 30 minutes "
                        "from the same beat; nothing is lost.", datetime.now(timezone.utc) + timedelta(minutes=30))
    try:
        changed = check_real(project_id, script)
    except picture_check.CheckUnavailable as exc:
        raise unfinished from exc
    if changed:
        script = read_script(project_id) or script
        write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), *[f"The real picture or clip of beat {n} did not show the right thing, so a cartoon picture is used." for n in changed]])
        stage_images(project_id, script)

    def remove(names: list[str]) -> None:  # a picture with problems is removed at once: it is made again right away (and first, after any stop)
        for name in names:
            slot = int(name[5:-4])
            beat = _beat(script, beat_of(slot))
            key = "variant_b" if slot >= SECOND else "variant"
            beat[key] = beat.get(key, 0) + 1
            (root / "images" / name).unlink(missing_ok=True)
            if slot < SECOND:  # a new wide picture: its close shot is derived from it, so it is made (and checked) again too
                close = image_name(slot + SECOND)
                if (root / "images" / close).is_file():
                    (root / "images" / close).unlink(missing_ok=True)
                    picture_check.forget(root, close)
        write_script_file(project_id, script)

    items = check_items(project_id, script)
    flagged_all: list[str] = []
    for first in range(0, len(items), CHECK_GROUP):  # a group of beats (about a dozen pictures) is finished before the next group is looked at
        group = items[first:first + CHECK_GROUP]
        numbers = [beat_of(int(item.names[0][5:-4])) for item in group]
        for attempt in range(config.explainer_check_retries + 1):
            results = picture_check._read(root)["results"]
            pending = [item for item in group if not all(name in results for name in item.names)]
            if not pending:
                break  # every beat of this group passed (or is flagged): never looked at again
            if not all((root / "images" / name).is_file() for item in pending for name in item.names):
                write_state(project_id, stage="images", message=f"Beats {numbers[0]}-{numbers[-1]}: making the pictures with mistakes again")
                stage_images(project_id, script)  # only the removed pictures are missing
            done = sum(all(name in results for name in other.names) for other in items)
            write_state(project_id, stage="images", message=f"Checking beats {numbers[0]}-{numbers[-1]}{' again (after remaking)' if attempt else ''} - {done} of {len(items)} beats done")
            picture_check.COLLAGE_ASKER = collage_asker()
            redo, flagged, finished = picture_check.review_strict(root, pending, config.ffmpeg_executable, Path(config.fonts_dir), check_gemini_key(config), model,
                                                                  config.groq_api_key, config.explainer_check_groq_model, config.explainer_check_retries, None, remove, CHECK_WORKERS)
            flagged_all += flagged
            if not finished:
                if redo:
                    stage_images(project_id, script)
                raise unfinished
            if not redo:
                break
        if not all((root / "images" / name).is_file() for item in group for name in item.names):
            stage_images(project_id, script)  # the last new try is made
    if flagged_all:
        write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"{len(flagged_all)} picture(s) still have problems after {config.explainer_check_retries} new tries (see the red notes on them): {', '.join(sorted(flagged_all))[:300]}"])


def voice_studio() -> VoiceStudio:
    config = get_config()
    engine = config.explainer_voice_engine
    return VoiceStudio(
        engine="edge" if engine == "edge" else "gemini", ffmpeg=config.ffmpeg_executable, ffprobe=config.ffprobe_executable,
        gemini_key=config.gemini_api_key, gemini_model=config.explainer_tts_model or config.gemini_tts_model, openai_key="",
        voices={"narrator": config.explainer_narrator_voice}, genders={"narrator": "male"}, speed=config.voice_speed * config.explainer_voice_pace, speaking_rate=config.explainer_speaking_rate or None,
        fallback_models=split_names(config.gemini_tts_fallback_models) if config.explainer_tts_fallback else [], profiles={"narrator": NARRATOR if config.explainer_voice_moods else CALM_NARRATOR},
        language=config.explainer_language, allow_edge_fallback=engine != "gemini", verify_key=config.groq_api_key,
    )


def with_emotion(studio: VoiceStudio, strong: bool = False) -> VoiceStudio:
    """Projects made since the voice got its 'emotion where needed' direction: the balanced (style 2: performing) narrator, and every take kept at the speed it was spoken."""
    studio.profiles["narrator"] = PERFORMING_NARRATOR if strong else BALANCED_NARRATOR
    studio.natural_pace = True
    return studio


def voice_part_info(block, result: dict) -> dict:
    return {"index": block.index, "beats": block.beats, "text": block.text, "file": Path(result["wav"]).name, "seconds": round(result["duration"], 1), "engine": result["engine"], "model": result.get("model", "")}


def stage_voice(project_id: str, script: dict) -> dict:
    """Record the narration in short takes. Every part is put on the review list as soon as it exists, so a video that runs out of the daily voice quota can still be reviewed."""
    config = get_config()
    root = project_dir(project_id)
    beats = flat_beats(script)
    state = state_or_empty(project_id)
    emotion = bool(state.get("voice_emotion"))
    strong = emotion and int(state.get("emotion_style") or 1) >= 2
    studio = with_emotion(voice_studio(), strong) if emotion else voice_studio()
    directions = emotion_directions(beats, strong) if emotion else []
    people = (script.get("cast") or {}).get("people", []) if config.explainer_story_cast and not config.explainer_single_voice else []  # one signature voice: no separate character voices
    speakers = (script.get("cast") or {}).get("lines", {}) if people else {}
    if people:  # every character speaks their quoted lines in a voice of their own
        voices, genders = casting.voice_for(people, config.explainer_narrator_voice, split_names(config.character_voices_male), split_names(config.character_voices_female))
        studio.voices.update(voices)
        studio.genders.update(genders)
        if strong:  # the character acts their own words in the feeling of the moment
            studio.profiles.update({person["id"]: f"{person['name']}, a {person.get('age', 'adult')} {person['gender']} person in this story, saying their own words with real feeling" for person in people})
    spoken = []
    for beat in beats:
        parts = casting.split_speech(beat["text"], speakers[str(beat["number"])]) if str(beat["number"]) in speakers else [("narrator", beat["text"])]
        for index, (speaker, text) in enumerate(parts):
            delivery = directions[beat["number"] - 1] if emotion else mood_direction(beat["delivery"]) if config.explainer_voice_moods else EXPLAINER_DELIVERY
            spoken.append({"beat_number": beat["number"], "speaker": speaker, "text": text, "delivery": delivery, "pause_before": beat["pause_before"] if index == 0 else 0.0})
    blocks = build_blocks(
        spoken,
        split_on_mood=config.explainer_voice_moods or emotion, max_chars=config.explainer_voice_chars,
    )
    results: list[dict] = []
    for index, block in enumerate(blocks):
        write_state(project_id, stage="voice", progress=55 + round(25 * index / len(blocks)), message=f"Voice {index + 1} of {len(blocks)}", voice={"done": index, "total": len(blocks)})
        try:
            results.append(studio.synthesize(block, root / "audio"))
        except VoicePaused as exc:
            write_state(project_id, gate="voice", voice={"done": len(results), "total": len(blocks)}, voice_blocks=[voice_part_info(b, r) for b, r in zip(blocks, results)])
            raise Paused(
                f"The free daily limit of the best voice is used up: {len(results)} of {len(blocks)} voice parts are ready and can be listened to below. The rest are made by themselves after the reset. {str(exc)[:120]}",
                datetime.now(timezone.utc) + timedelta(minutes=90),
            ) from exc
        write_state(project_id, gate="voice", voice_blocks=[voice_part_info(b, r) for b, r in zip(blocks, results)])  # this part can already be listened to
    timeline = assemble_voice_track(blocks, results, root / "audio" / "voice.wav")
    (root / "audio" / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False), encoding="utf-8")
    write_state(project_id, voice={"done": len(blocks), "total": len(blocks)}, voice_blocks=[voice_part_info(b, r) for b, r in zip(blocks, results)])
    return timeline


SHOT_SECONDS = 3.4  # moving stock footage may advance every 3-4 s; a still picture stays one continuous animated shot
MIN_SHOT = 2.2
LOOKS = ((1.0, 0.5, 0.5), (1.45, 0.34, 0.42), (1.3, 0.68, 0.55), (1.6, 0.5, 0.35))  # (zoom, focus x, focus y): wide, close left, close right, detail


def _folder_has_character(folder: Path) -> bool:
    """Whether the project that owns this pictures folder may show the host (any folder that is not a project of the studio keeps the host, as before)."""
    try:
        return channels.has_character(state_or_empty(folder.parent.name))
    except ValueError:
        return True


def make_shots(beats: list[dict], timeline: dict, folder: Path, second: bool = True) -> list[Shot]:
    """Build the visual timeline without showing the same still twice.

    Moving stock can advance through several portions of its clip. A still image,
    however, remains one continuous animated shot for the whole narration beat.
    When a genuinely separate close picture exists, the wide and close pictures
    are each used once instead of alternating back to an image already shown.
    """
    shots: list[Shot] = []
    for beat in beats:
        span = timeline["beats"][beat["number"]]
        duration = max(0.5, span["end"] - span["start"])
        parts = max(1, min(len(LOOKS), round(duration / SHOT_SECONDS)))
        while parts > 1 and duration / parts < MIN_SHOT:
            parts -= 1
        clip = next((p for p in (folder.parent / "stock" / f"beat_{beat['number']:03d}{suffix}" for suffix in (".mp4", ".jpg")) if p.is_file()), folder.parent / "stock" / f"beat_{beat['number']:03d}.mp4")
        studio = Path(get_config().explainer_studio_image)
        overlay = bink_overlay(beat.get("bink", ""), beat.get("delivery", ""), beat.get("image_prompt", "")) if _folder_has_character(folder) else None  # no studio TV and no host on the Bink AI channel
        if beat.get("media") in STOCK_KINDS and clip.is_file() and studio.is_file() and overlay:  # the real clip plays on a TV in BINK's studio, with the matching BINK emotion/action beside it
            info = json.loads(clip.with_suffix(".json").read_text(encoding="utf-8")) if clip.with_suffix(".json").is_file() else {}
            for part in range(parts):
                start = span["start"] + duration * part / parts
                end = span["start"] + duration * (part + 1) / parts
                shots.append(Shot(
                    number=len(shots) + 1, image=studio, start=start, duration=end - start, beat=beat["number"], new_picture=part == 0, impact=bool(beat["impact"]) and part == 0,
                    words=[word for word in span.get("words", []) if start <= word["start"] < end or (part == parts - 1 and word["start"] >= end)],
                    video=clip, video_start=1.0 + part * SHOT_SECONDS if clip.suffix == ".mp4" else 0.0, video_crop=info.get("crop", ""), pose=overlay, studio=studio,
                ))
            continue
        wide, close = folder / image_name(beat["number"]), folder / image_name(beat["number"] + SECOND)
        has_close = second and close.is_file()
        parts = 2 if has_close and duration >= 2 * MIN_SHOT else 1
        for part in range(parts):
            start = span["start"] + duration * part / parts
            end = span["start"] + duration * (part + 1) / parts
            image = close if has_close and part % 2 == 1 else wide
            # Each still is already animated for its full screen time. Reframing
            # the same file as another cut reads as an accidental duplicate.
            zoom, focus_x, focus_y = LOOKS[0]
            words = [word for word in span.get("words", []) if start <= word["start"] < end or (part == parts - 1 and word["start"] >= end)]
            shots.append(Shot(
                number=len(shots) + 1, image=image, start=start, duration=end - start, punch_in=part > 0, words=words,
                impact=bool(beat["impact"]) and part == 0, new_picture=part == 0 or has_close, beat=beat["number"], zoom=zoom, focus_x=focus_x, focus_y=focus_y,
            ))
    return shots


def parallax_enabled(project_id: str) -> bool:
    """Whether this video's pictures get the parallax camera: the project's own choice, else the studio setting (EXPLAINER_PARALLAX)."""
    value = state_or_empty(project_id).get("parallax")
    return bool(get_config().explainer_parallax if value is None else value)


def wants_depth(project_id: str, beat: dict, setting: str = "") -> bool:
    """Whether this beat's picture is drawn in clear depth layers: only where the depth camera may be used."""
    if not parallax_enabled(project_id):
        return False
    from . import parallax_plan

    return parallax_plan.is_candidate({**beat, "flat_style": parallax_plan.flat_style(setting)}, parallax_mode(project_id))


# ---------------------------------------------------------------- the picture look (10 options, one is chosen per video)
_theme_lock = threading.Lock()


def project_theme(state: dict) -> str:
    """The picture look of a project: the owner's own choice, else the default of its channel (Bink: anime, Bink AI: clay)."""
    own = (state or {}).get("theme", "")
    return own if visual_themes.get(own) else channels.default_theme(channels.channel_of(state), get_config())


def theme_previews_dir(project_id: str) -> Path:
    return project_dir(project_id) / "themes"


def themes_view(project_id: str) -> dict:
    state = state_or_empty(project_id)
    folder = theme_previews_dir(project_id)
    return {"selected": project_theme(state), "default": channels.default_theme(channels.channel_of(state), get_config()), "own_choice": bool(state.get("theme")), "busy": bool(state.get("theme_previews_busy")), "error": state.get("theme_previews_error", ""),
            "themes": [{"id": t["id"], "name": t["name"], "summary": t["summary"], "with_bink": t["with_bink"], "preview": (folder / f"{t['id']}.jpg").is_file()} for t in visual_themes.THEMES]}


def set_theme(project_id: str, theme: str) -> dict:
    if not visual_themes.get(theme):
        raise ValueError("Unknown look")
    write_state(project_id, theme=theme)
    return themes_view(project_id)


def _sample_beat(script: dict) -> dict:
    """A scene that shows a place and shows what a look can do: the first picture beat that is not a close-up, a stock clip or the host."""
    beats = flat_beats(script)
    for beat in beats[1:] + beats[:1]:
        text = beat.get("image_prompt", "")
        if beat.get("media") not in STOCK_KINDS and not re.search(r"close[- ]?up|macro|hands?\b|face", text, re.I):
            return {**beat, "bink": "none"}
    return {**beats[0], "bink": "none"}


def make_theme_previews(project_id: str) -> None:
    """One sample picture (the same scene) in each of the 10 looks, so the owner can choose. Costs 10 pictures of the daily free quota; a preview that exists is kept."""
    if not _theme_lock.acquire(blocking=False):
        return
    try:
        config = get_config()
        script = read_script(project_id)
        if script is None:
            raise FileNotFoundError("The script is not written yet")
        state = state_or_empty(project_id)
        short = is_short(state)
        folder = theme_previews_dir(project_id)
        folder.mkdir(exist_ok=True)
        width, height = generation_size(state)
        client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_image_model, width, height)
        beat = _sample_beat(script)
        write_state(project_id, theme_previews_busy=True, theme_previews_error="")
        for theme in visual_themes.THEMES:
            target = folder / f"{theme['id']}.jpg"
            if target.is_file():
                continue
            prompt = build_image_prompt(beat, script["setting"], config.explainer_character_look, style=visual_themes.style_text(theme["id"], short))
            try:
                client.generate(prompt, target)
            except ImageQuotaExhausted:
                write_state(project_id, theme_previews_error="The free daily picture limit is used up. The rest can be made after the reset (05:30 India time).")
                break
            except ImageFlagged:
                continue
    except Exception as exc:  # a preview problem never stops anything else
        write_state(project_id, theme_previews_error=str(exc)[:200])
    finally:
        write_state(project_id, theme_previews_busy=False)
        _theme_lock.release()


def start_theme_previews(project_id: str) -> None:
    threading.Thread(target=make_theme_previews, args=(project_id,), daemon=True).start()


def parallax_mode(project_id: str) -> str:
    """Depth is selective: normal motion stays primary and only suitable scenes get parallax.

    Older projects may still contain ``parallax_mode: all``. Treat that value as
    Auto so a legacy setting can never put depth motion on every picture again.
    """
    return "auto"


def apply_depth(project_id: str, script: dict, beats: list[dict], shots: list, vertical: bool | None = None) -> dict:
    """Choose the pictures that get the parallax camera (and a different move for each) and switch it on for their shots."""
    if not parallax_enabled(project_id):
        if state_or_empty(project_id).get("parallax_summary"):
            write_state(project_id, parallax_summary="Depth camera off")
        return {}
    from . import parallax_plan

    write_state(project_id, message="Choosing the pictures that get depth")
    short = state_or_empty(project_id).get("format") == "short" if vertical is None else vertical
    config = get_config()
    mode = parallax_mode(project_id)
    depth_beats = [{**beat, "flat_style": True} for beat in beats] if parallax_plan.flat_style(script.get("setting", "")) else beats
    decisions = parallax_plan.direct(shots, depth_beats, mode=mode, share=config.explainer_parallax_share,
                                     strength=config.explainer_parallax_strength, vertical=short)
    write_state(project_id, parallax_summary=f"{len(decisions)} of {len(beats)} scenes planned for depth ({mode} mode)" if decisions else "No scene selected for depth")
    return decisions


def stage_render(project_id: str, script: dict, timeline: dict) -> tuple[Path, float]:
    config = get_config()
    root = project_dir(project_id)
    beats = flat_beats(script)
    shots = make_shots(beats, timeline, root / "images", second=bool(script.get("second_pictures")))
    write_state(project_id, stage="editing", progress=80, message="Directing camera movement, transitions and cinematic treatment")
    edit_plan = editing_director.load_or_create(root, beats, timeline)
    editing_director.apply(shots, edit_plan)
    depth_plan = apply_depth(project_id, script, beats, shots)
    write_state(project_id, editing_summary=edit_plan["summary"])
    write_state(project_id, stage="sound", progress=81, message="Composing the music and sound effects")
    mood = script.get("mood") or config.explainer_music
    mood_spans = []
    if config.explainer_music_per_section and all(section.get("mood") for section in script["sections"]):
        number = 1
        for section in script["sections"]:
            first, count = number, len(section["beats"])
            number += count
            if first in timeline["beats"]:
                picked = read_state(project_id).get("music_choice", {}).get(str(script["sections"].index(section)))
                track = music_folder(section["mood"]) / picked if picked else None
                mood_spans.append((timeline["beats"][first]["start"], timeline["beats"][number]["start"] if number in timeline["beats"] else timeline["total"], section["mood"], track if track and track.is_file() else None))
    for shot in shots:  # the key fact of a section stays on the screen as a label while the voice rests
        if beats[shot.beat - 1].get("show") and beats[shot.beat - 1].get("show_label") and shot is [s for s in shots if s.beat == shot.beat][-1]:
            shot.callout = beats[shot.beat - 1]["show_label"]
    sfx = root / "audio" / "sfx"
    sfx.mkdir(parents=True, exist_ok=True)
    pauses = [(timeline["beats"][beat["number"]]["start"] - beat["pause_before"], timeline["beats"][beat["number"]]["start"])
              for beat in beats if beat.get("pause_before", 0) >= 1.5 and beat["number"] in timeline["beats"]]
    situational = None  # sounds that fit the story; a problem here never stops the video
    if config.explainer_sound_effects and config.explainer_situational_sfx:
        try:
            write_state(project_id, stage="sound", progress=82, message="Choosing sounds that fit the story")
            events, beds = foley.schedule(foley.plan_for(root / "audio", beats, _quick_providers(config)), timeline)
            situational = foley.render(events, beds, timeline["total"], Path(config.sfx_dir), config.ffmpeg_executable, zlib.crc32(project_id.encode()), synth=config.explainer_synth_sfx)
        except Exception as exc:
            write_state(project_id, warnings=[*read_state(project_id).get("warnings", []), f"The story sounds were skipped ({str(exc)[:100]}). The video has music and the usual effects."])
    designer = SoundDesigner(config.ffmpeg_executable, config.music_dir)
    audio = designer.mix(
        root / "audio" / "voice.wav", root / "audio" / "mix.wav", duration=timeline["total"], swell_spans=pauses, mood_spans=mood_spans, with_effects=config.explainer_sound_effects, foley=situational,
        cuts=[shot.start for shot in shots[1:] if shot.new_picture], accents=sorted([shot.start for shot in shots if shot.impact] + [end for _, end in pauses]), tense_spans=[],
        mood=mood, accent=ACCENTS.get(mood, "chime"), work_dir=sfx, seed=zlib.crc32(project_id.encode()),
    )
    (root / "audio" / "music_used.json").write_text(json.dumps(getattr(designer, "last_tracks", []), ensure_ascii=False), encoding="utf-8")
    write_state(project_id, stage="rendering", progress=86, message=f"Rendering {len(shots)} shots into the final video")
    editor = VideoEditor(config.ffmpeg_executable, config.ffprobe_executable, Path(config.fonts_dir))
    resolution = config.short_resolution if is_short(state_or_empty(project_id)) else config.explainer_resolution
    result = editor.render(title="", shots=shots, audio=audio, resolution=resolution, project_root=root)
    if depth_plan:
        layered = len({shot.beat for shot in shots if shot.parallax_rendered})
        fallback = len(depth_plan) - layered
        summary = f"{layered} of {len(beats)} scenes rendered with depth ({parallax_mode(project_id)} mode)"
        if fallback:
            summary += f"; {fallback} fell back to 2D motion"
        write_state(project_id, parallax_summary=summary)
    return result


def clock(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}" if seconds < 3600 else f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def chapters(script: dict, timeline: dict) -> str:
    lines = []
    number = 1
    for section in script["sections"]:
        lines.append(f"{clock(timeline['beats'][number]['start'])} {section['heading']}")
        number += len(section["beats"])
    lines[0] = "0:00 " + lines[0].split(" ", 1)[1]  # YouTube needs the first chapter at 0:00
    return "\n".join(lines)


def load_timeline(project_id: str) -> dict:
    timeline = json.loads((project_dir(project_id) / "audio" / "timeline.json").read_text(encoding="utf-8"))
    timeline["beats"] = {int(number): span for number, span in timeline["beats"].items()}
    return timeline


def load_metadata(root: Path) -> LongMetadata | None:
    path = metadata_path(root)
    return LongMetadata.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def kit_note(project_id: str, message: str, progress: int | None = None) -> None:
    """What the publishing kit is doing right now: it becomes the message of the project and one more line of the log that the page shows (the last 12 lines)."""
    log = [*read_state(project_id).get("kit_log", []), {"at": datetime.now(timezone.utc).isoformat(), "text": message}][-12:]
    write_state(project_id, message=message, kit_log=log, **({"progress": progress} if progress is not None else {}))


def stage_package(project_id: str, script: dict, timeline: dict, *, reuse_text: bool = False) -> None:
    """Research the topic, write the publishing text, and prepare copy-ready thumbnail prompts for an external image AI.
    Nothing here can fail the video: a part that does not work is reported on the page and can be redone.
    `reuse_text` keeps publishing text that is already written while refreshing its external-AI prompts."""
    config = get_config()
    root = project_dir(project_id)
    warnings: list[str] = []
    meta: LongMetadata | None = None
    if not (reuse_text and metadata_path(root).is_file()):
        write_state(project_id, stage="package", progress=94)
        data = {"seeds": [], "suggestions": [], "videos": [], "common_tags": [], "error": ""}
        if script.get("publish_package"):
            kit_note(project_id, "Preparing the publishing copy supplied with the script", 96)
        else:
            kit_note(project_id, "Researching what works on YouTube for this topic")
            try:
                data = research(config.youtube_api_key, script, read_state(project_id).get("topic", ""))
            except Exception as exc:
                data["error"] = f"The research could not be done: {str(exc)[:140]}"
            (root / "research.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            if data["error"]:
                warnings.append(str(data["error"]))
            kit_note(project_id, "Writing titles, description, tags and thumbnail prompts", 96)
        try:
            short = is_short(state_or_empty(project_id))
            meta = build_metadata(script, brief(data), config.explainer_language, config.explainer_character_name, "" if short else chapters(script, timeline), data, short=short, no_character=not channels.has_character(state_or_empty(project_id)))
            metadata_path(root).write_text(meta.model_dump_json(indent=2), encoding="utf-8")
            (root / "youtube.txt").write_text(render_text(meta), encoding="utf-8")
        except Exception as exc:
            warnings.append(f"The title, description and tags could not be written ({str(exc)[:450]}). Press 'Remake the publishing kit' to try again.")
    else:
        meta = load_metadata(root)
        if meta is None and not any("could not be written" in w for w in warnings):
            warnings.append("The title, description and tags were never written. Press 'Write the publishing text' to make them.")
    if is_short(state_or_empty(project_id)):
        write_state(project_id, package_warnings=warnings)
        return
    concepts = meta.thumbnails if meta and meta.thumbnails else fallback_concepts(script, config.explainer_character_name)
    if meta is not None:
        library = _bink_library()
        prompts: list[str] = []
        def shown(path: Path) -> str:  # the file as the user finds it in the studio folder
            try:
                return path.resolve().relative_to(REPOSITORY_ROOT.resolve()).as_posix()
            except ValueError:
                return str(path)

        namer = sheet_namer()
        pictures = sorted((root / "images").glob("beat_0*.jpg"))
        for index, concept in enumerate(concepts[:3]):
            choice = library.select(action=concept.scene, emotion=concept.emotion, situation=concept.background) if library else None
            pose = f"studio_assets/characters/bink/poses/{choice.path.name}" if choice else "studio_assets/characters/bink/reference/host.png"
            people_refs = []
            for person in (script.get("cast") or {}).get("people", []):  # the story's people in this idea: the drawing of their sheet with the thumbnail's feeling
                if any(len(part) > 2 and part.lower() in concept.scene.lower() for part in (person["name"], *person["name"].split())):
                    drawing = casting.pick_reference(root, person, concept.emotion, concept.scene, close_up=True, ask=namer)
                    if drawing:
                        people_refs.append((person["name"], shown(drawing)))
            style = shown(pictures[min(len(pictures) - 1, 3 + index * 7)]) if pictures else ""  # a picture of this video: the look the thumbnail copies
            prompts.append(external_thumbnail_prompt(concept, script, index, pose, character=channels.has_character(state_or_empty(project_id)), people_refs=people_refs, style_ref=style))
        meta.thumbnail_prompts = prompts
        metadata_path(root).write_text(meta.model_dump_json(indent=2), encoding="utf-8")
        (root / "youtube.txt").write_text(render_text(meta), encoding="utf-8")
    write_state(project_id, package_warnings=warnings)


# ---------------------------------------------------------------- the job
GATES = {  # the review steps: where the project stops until the user approves, how far along it is, and what it tells the user
    "script": (10, "The script is ready. Read it, change anything you like, then approve it to make the pictures."),
    "images": (55, "The pictures are ready. Look at each one: make a new one, change its text or upload your own, then approve to make the voice."),
    "voice": (80, "The voice is ready. Listen to each part and redo any you do not like, then approve to render the video."),
    "final": (94, "The video is rendered. Watch it from beginning to end, check the report and the YouTube title, description and tags on the Publish tab, then approve to finish."),
}
GATE_ORDER = ("script", "images", "voice", "final")


def approved_gates(state: dict) -> set[str]:
    return set(state.get("approved_gates", [])) | ({"script"} if state.get("approved") else set())


def wait_at(project_id: str, gate: str) -> bool:
    """Stop at the review step until its approval is recorded."""
    state = read_state(project_id)
    if gate in approved_gates(state):
        return False
    progress, message = GATES[gate]
    write_state(project_id, status="awaiting_approval", stage=f"review_{gate}", gate=gate, progress=progress, message=message, auto_approve=False,
                script_event=("review", "Script ready. Waiting for your approval before making pictures.") if gate == "script" else None)
    return True


def run(project_id: str) -> None:
    """Do whatever is still to do for this project; stops at the approval gate, at a quota pause, or when finished."""
    try:
        config = get_config()
        write_state(project_id, status="running", error=None, resume_after=None, gate=None)
        script = stage_script(project_id)
        write_state(project_id, title=script["title"], beat_count=len(flat_beats(script)))
        fresh = "script" not in approved_gates(read_state(project_id))  # the script is still to be approved: this is the moment to cast it and to check it
        if fresh:
            script = stage_cast(project_id, script)
        script = stage_continuity(project_id, script)  # once, before any picture: also for a project whose script was approved before this existed
        if fresh:
            stage_preproduction(project_id, script)
        if wait_at(project_id, "script"):
            return
        stage_cast_sheets(project_id, script)
        stage_images(project_id, script)
        stage_check(project_id, script)
        if wait_at(project_id, "images"):
            return
        timeline = stage_voice(project_id, script)
        # Narration timing is the edit's clock.  Prepare the whole cinematic plan
        # now so the creator can inspect or tune it before the first render.
        if timeline.get("beats"):  # old/imported projects may not yet have word timing
            edit_plan = editing_director.load_or_create(project_dir(project_id), flat_beats(script), timeline)
            write_state(project_id, editing_summary=edit_plan["summary"])
        if wait_at(project_id, "voice"):
            return
        write_state(project_id, gate=None)
        final_path = project_dir(project_id) / "final.mp4"
        if final_path.is_file() and read_state(project_id).get("duration"):
            final, duration = final_path, float(read_state(project_id)["duration"])
        else:
            write_state(project_id, stage="rendering", message="Waiting for the render worker")
            with _render_slot:
                write_state(project_id, stage="rendering", message="Preparing the final render")
                final, duration = stage_render(project_id, script, timeline)
            write_state(project_id, final="final.mp4", duration=round(duration, 1), message="Running final technical QC")
            qc = production_quality.final_qc(final, config.ffprobe_executable, config.ffmpeg_executable, duration)
            write_state(project_id, final_qc=qc)
        if not metadata_path(project_dir(project_id)).is_file():
            stage_package(project_id, script, timeline)
        if wait_at(project_id, "final"):
            return
        stage_package(project_id, script, timeline, reuse_text=True)
        ready = f"Short ready ({duration:.0f} seconds)" if is_short(state_or_empty(project_id)) else f"Video ready ({duration / 60:.1f} minutes)"
        write_state(project_id, status="completed", stage="completed", progress=100, message=ready, final="final.mp4", duration=round(duration, 1))
    except Cancelled:
        _cancelling.discard(project_id)
        write_state(project_id, status="cancelled", message="Cancelled. Everything made so far is kept: Continue goes on from there, or delete the project.")
    except Paused as pause:
        write_state(project_id, status="paused", message=pause.message, resume_after=pause.resume_after.isoformat())
    except Exception as exc:  # the job boundary: a busy or limited service pauses the project, anything else stops it with the exact reason
        pause = pause_for(str(exc))
        retries = read_state(project_id).get("auto_retries", 0) + 1
        if pause and retries <= MAX_AUTO_RETRIES:
            reason, minutes = pause
            write_state(
                project_id, status="paused", auto_retries=retries, resume_after=(datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(),
                message=f"{reason}. Nothing is lost: the video continues by itself in about {minutes} minutes. ({str(exc)[:140]})", error=None,
            )
        else:
            write_state(project_id, status="failed", message=str(exc), error=str(exc))


def _job(project_id: str, task) -> None:
    try:
        while True:
            with _one_at_a_time.turn(project_id, reserved=True) as acquired:
                if not acquired:
                    return
                try:
                    task(project_id)
                    return
                except Cancelled:
                    write_state(project_id, status="cancelled", message="Cancelled. Continue to reuse the work already done.")
                    return
                except SteppedAside:
                    with _state_lock:
                        if project_id in _cancelling:
                            write_state(project_id, status="cancelled", message="Cancelled. Continue to reuse the work already done.")
                            return
                        priority = _stepping_aside.pop(project_id)
                        write_state(project_id, status="queued", message="Waiting to continue after the priority video.")
                        _one_at_a_time.requeue_after(project_id, priority)
    finally:
        with _state_lock:
            _running.discard(project_id)
            _cancelling.discard(project_id)
            _stepping_aside.pop(project_id, None)
            _package_jobs.discard(project_id)


def run_package(project_id: str) -> None:
    try:
        write_state(project_id, status="running", stage="package", progress=94, message="Making the publishing kit", kit_busy=True, kit_log=[])
        kit_note(project_id, "Remaking the publishing kit and external-AI thumbnail prompts")
        stage_package(project_id, read_script(project_id) or {}, load_timeline(project_id))
        write_state(project_id, status="completed", stage="completed", progress=100, message="The publishing kit is ready", kit_busy=False)
    except Cancelled:
        _cancelling.discard(project_id)
        write_state(project_id, status="completed", stage="completed", progress=100, message="Cancelled. The video itself is untouched.", kit_busy=False)
    except Exception as exc:  # the video itself is untouched
        write_state(project_id, status="completed", stage="completed", progress=100, message=f"The publishing kit could not be made: {str(exc)[:200]}", kit_busy=False)


def start_package(project_id: str) -> bool:
    """Make the publishing kit and copy-ready external-AI prompts again in the background."""
    return _start_job(project_id, run_package)

def cancel(project_id: str) -> dict:
    """Stop a project: a working one stops at its next progress report (a picture or a voice part that is being made is finished first); any other one is marked cancelled at once. Nothing made so far is deleted."""
    with _state_lock:
        state = read_state(project_id)
        if state.get("status") in ("completed", "cancelled") or project_id in _cancelling:
            return state
        if _one_at_a_time.remove(project_id):
            if project_id in _package_jobs:
                return write_state(project_id, status="completed", stage="completed", progress=100,
                                   message="Publishing kit refresh cancelled.", kit_busy=False)
        elif project_id in _running and state.get("status") in ACTIVE:
            _stepping_aside.pop(project_id, None)
            result = write_state(project_id, message="Cancelling. It stops at the next safe point.")
            _cancelling.add(project_id)
            return result
        return write_state(project_id, status="cancelled", message="Cancelled. Continue to reuse the work already done.")


def delete(project_id: str) -> None:
    """Remove a project and all its files. A working project must be cancelled first."""
    import shutil
    state = read_state(project_id)
    with _state_lock:
        working = project_id in _running
    if working or state.get("status") in ACTIVE:
        raise ValueError("The project is working right now. Cancel it first, then delete it.")
    shutil.rmtree(project_dir(project_id))


def start(project_id: str, front: bool = False) -> bool:
    """Run the project in the background unless it is already running. With front=True it waits at the front of the line instead of the back."""
    return _start_job(project_id, run, front)


def _start_job(project_id: str, task, front: bool = False) -> bool:
    with _state_lock:
        if project_id in _running:
            return False
        package = task is run_package
        if package:
            write_state(project_id, status="queued", stage="package", message="Waiting to refresh the publishing kit", kit_busy=True)
        else:
            write_state(project_id, status="queued", message="Waiting to start", kit_busy=False)
        _running.add(project_id)
        if package:
            _package_jobs.add(project_id)
        _one_at_a_time.join(project_id, front)
        try:
            threading.Thread(target=_job, args=(project_id, task), name=f"explainer-{project_id}", daemon=True).start()
        except RuntimeError:
            _one_at_a_time.remove(project_id)
            _running.discard(project_id)
            _package_jobs.discard(project_id)
            raise
        return True


def queue() -> dict:
    """Which project works right now and the order of the ones waiting for their turn."""
    active, waiting = _one_at_a_time.active_snapshot()
    return {"working": next(iter(active), None), "active": active, "waiting": waiting, "slots": _one_at_a_time.slots}


def run_next(project_id: str) -> dict:
    """Make this project the next one to work: a waiting project moves to the front of the line; a stopped one (paused, cancelled or failed) starts again from the front."""
    with _state_lock:
        state = read_state(project_id)
        if project_id in _one_at_a_time.active_snapshot()[0]:
            return state
        if not _one_at_a_time.move_to_front(project_id):
            if state.get("status") == "awaiting_approval":
                raise ValueError("This video waits for your approval. Approve it first, then it can run.")
            if state.get("status") == "completed":
                raise ValueError("This video is already finished.")
            if not start(project_id, front=True):
                return read_state(project_id)
        return write_state(project_id, status="queued", message="Next in line: it starts when a worker is free.")


def run_now(project_id: str) -> dict:
    """Make this project work now: it goes to the front of the line, and the working video makes way at its next safe point (the picture or voice part being made is finished first).
    The video that made way goes back to the front of the line and later continues from where it stopped; nothing is lost."""
    with _state_lock:
        state = run_next(project_id)
        active, waiting = _one_at_a_time.active_snapshot()
        if project_id in waiting and len(active) == _one_at_a_time.slots:
            for working in reversed(active):
                if working not in _running or working in _package_jobs or working in _cancelling:
                    continue
                if read_state(working)["status"] not in ACTIVE:
                    continue
                if working not in _stepping_aside:
                    write_state(working, message=f"Making way for {project_id} at the next safe point.")
                _stepping_aside[working] = project_id
                break
        return state


def new_project_settings(short: bool, seconds: int = 0, channel: str = channels.DEFAULT_CHANNEL) -> dict:
    """What a new project remembers about how it is made (older projects without these keep working the way they were made)."""
    settings: dict[str, bool | str | int] = {"voice_emotion": get_config().explainer_voice_emotion, "emotion_style": 2, "sheet_model_big": True, "strict_pictures": True, "format": "short" if short else "long", "channel": channels.normalise(channel)}
    if short and seconds:  # only a Short from an imported script knows its length (its own lines); a written Short is as long as its story needs
        settings["seconds"] = max(30, min(180, seconds))
    return settings


def create(topic: str, minutes: int, *, analysis_id: str = "", short: bool = False, seconds: int = 0, channel: str = channels.DEFAULT_CHANNEL) -> dict:
    config = get_config()
    project_id = reserve_project_id()
    analysis = topic_intelligence.load(analysis_id, topic) if analysis_id else None
    if analysis:
        (project_dir(project_id) / "topic_analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=1), encoding="utf-8")
    state = write_state(
        project_id, id=project_id, topic=topic.strip(), title=topic.strip()[:100], minutes=minutes, language=config.explainer_language, auto_approve=False, approved=False,
        status="queued", stage="queued", progress=0, message="Waiting to start", topic_analysis_id=analysis_id if analysis else "", created_at=datetime.now(timezone.utc).isoformat(),
        **new_project_settings(short, seconds, channel),
    )
    start(project_id)
    return state


def create_import(text: str, *, format_hint: str | None = None, channel: str = channels.DEFAULT_CHANNEL) -> dict:
    """A video from a script that was written outside the studio (a Short when the text has a SCRIPT: line). Raises script_import.ScriptFormatError (with what to change) when the text cannot be used."""
    parsed = script_import.parse(text, format_hint=format_hint)
    short = bool(parsed.get("short"))
    config = get_config()
    project_id = reserve_project_id()
    (project_dir(project_id) / "script_source.txt").write_text(text, encoding="utf-8")
    state = write_state(
        project_id, id=project_id, topic=parsed["title"], title=parsed["title"][:100], minutes=max(1, round(script_import.estimated_minutes(parsed))), language=config.explainer_language,
        auto_approve=False, approved=False, imported=True, warnings=parsed["warnings"], status="queued", stage="queued", progress=0, message="Waiting to start",
        created_at=datetime.now(timezone.utc).isoformat(), **new_project_settings(short, round(script_import.estimated_minutes(parsed) * 60), channel),
    )
    start(project_id)
    return state


def grant(project_id: str) -> str:
    """Approve the review step the project is waiting at. Returns which step it was."""
    state = read_state(project_id)
    gate = state.get("gate") or "script"
    write_state(project_id, approved_gates=sorted(approved_gates(state) | {gate}), approved=state.get("approved", False) or gate == "script",
                script_event=("approved", "Script approved. Visual production can begin.") if gate == "script" else None)
    return gate


def approve(project_id: str, force: bool = False) -> str:
    state = read_state(project_id)
    if (state.get("gate") or "script") == "script" and not force:
        report_path = project_dir(project_id) / production_quality.QUALITY_FILE
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
        if not report:
            raise ValueError("The script changed after its quality review. Run 'Check the script' again before approval.")
        if not report.get("passed"):
            raise ValueError(f"Script quality is {report.get('score', 0)}/100; 85 is required. Fix the listed issues and run the review again, or explicitly approve anyway.")
    if (state.get("gate") or "script") == "script" and get_config().explainer_require_theme and not visual_themes.get(project_theme(state)):
        raise ValueError("Choose the look of the pictures first (Script review: 'Picture look'). Every picture of the video is then drawn in that one style.")
    gate = grant(project_id)
    start(project_id)
    return gate


def _discard_render_and_package(project_id: str) -> None:
    """Forget outputs that can no longer be trusted after an earlier production step is reopened."""
    root = project_dir(project_id)
    for path in (root / "final.mp4", root / "research.json", root / "youtube.txt", metadata_path(root)):
        path.unlink(missing_ok=True)


def rewind(project_id: str, target: str) -> dict:
    """Reopen an earlier review gate and invalidate only work downstream from it."""
    if target not in GATE_ORDER[:-1]:
        raise ValueError("Choose script, images or voice")
    state = read_state(project_id)
    approved = approved_gates(state)
    before = set(GATE_ORDER[:GATE_ORDER.index(target)])
    kept = sorted(approved & before, key=GATE_ORDER.index)
    root = project_dir(project_id)
    _discard_render_and_package(project_id)
    if target == "script":
        audio = root / "audio"
        for path in audio.glob("block_*.*") if audio.is_dir() else ():
            path.unlink(missing_ok=True)
        for name in ("voice.wav", "timeline.json", "mix.wav"):
            (audio / name).unlink(missing_ok=True)
    progress, message = GATES[target]
    changes: dict[str, object] = {
        "status": "awaiting_approval", "stage": f"review_{target}", "gate": target, "progress": progress,
        "message": message, "approved_gates": kept, "approved": "script" in kept, "auto_approve": False,
        "final": None, "duration": None, "final_qc": None, "package_warnings": [], "kit_busy": False,
    }
    if target == "script":
        changes.update({"voice": {"done": 0, "total": 0}, "voice_blocks": []})
    return write_state(project_id, **changes)


def editing_plan(project_id: str) -> dict:
    """The editable post-production plan, available as soon as narration timing exists."""
    root = project_dir(project_id)
    script = read_script(project_id)
    timeline_file = root / "audio" / "timeline.json"
    if script is None or not timeline_file.is_file():
        raise FileNotFoundError("Voice timing is not ready yet")
    return editing_director.load_or_create(root, flat_beats(script), load_timeline(project_id))


def update_editing_plan(project_id: str, beat: int, changes: dict) -> dict:
    editing_plan(project_id)
    return editing_director.update(project_dir(project_id), beat, changes)


def rerender_with_editing(project_id: str) -> dict:
    """Render the current editing plan again while keeping pictures, voices, music choices and publishing text."""
    state = read_state(project_id)
    if state.get("status") in ACTIVE:
        raise ValueError("The project is already working")
    root = project_dir(project_id)
    if not (root / "audio" / "timeline.json").is_file():
        raise ValueError("The voice timing is not ready yet")
    editing_plan(project_id)
    (root / "final.mp4").unlink(missing_ok=True)
    approved = approved_gates(state) - {"final"}
    write_state(
        project_id, status="queued", stage="editing", progress=80, gate=None,
        message="Waiting to render the updated cinematic edit", approved_gates=sorted(approved, key=GATE_ORDER.index),
        final=None, duration=None, final_qc=None, error=None,
    )
    start(project_id)
    return read_state(project_id)


def _beat(script: dict, number: int) -> dict:
    count = 0
    for section in script["sections"]:
        for beat in section["beats"]:
            count += 1
            if count == number:
                return beat
    raise IndexError(number)


def regenerate_picture(project_id: str, number: int, note: str = "") -> None:
    """Throw one picture away; the next run asks for a new one with a different camera angle or lighting. `note`: what was wrong with it (the new one is told to avoid it)."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    beat = _beat(script, beat_of(number))
    key = "variant_b" if number >= SECOND else "variant"
    beat[key] = beat.get(key, 0) + 1
    write_script_file(project_id, script)
    root = project_dir(project_id)
    if note:
        data = picture_check._read(root)
        data["last_problems"][image_name(number)] = note
        picture_check._write(root, data)
    (root / "images" / image_name(number)).unlink(missing_ok=True)
    drop_plates(root, image_name(number))
    picture_check.forget(root, image_name(number))
    (root / "final.mp4").unlink(missing_ok=True)


def regenerate_stock(project_id: str, number: int) -> None:
    """Send the clip of a stock beat away: the next run finds the next best clip for the same words."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    beat = _beat(script, number)
    if beat.get("media") not in STOCK_KINDS:
        raise ValueError("This beat shows a cartoon picture, not a real clip or diagram")
    beat["stock_pick"] = beat.get("stock_pick", 0) + 1
    write_script_file(project_id, script)
    for suffix in (".mp4", ".jpg", ".json"):
        (stock_dir(project_id) / f"beat_{number:03d}{suffix}").unlink(missing_ok=True)
    (project_dir(project_id) / "final.mp4").unlink(missing_ok=True)


def _use_clip(project_id: str, script: dict, number: int, query: str, pick: int = 0) -> None:
    beat = _beat(script, number)
    beat.update({"media": "stock", "stock_query": query, "stock_pick": pick})
    write_script_file(project_id, script)
    (stock_dir(project_id) / f"beat_{number:03d}.jpg").unlink(missing_ok=True)  # a video replaces a diagram of this beat
    (project_dir(project_id) / "final.mp4").unlink(missing_ok=True)  # the pictures of this beat stay on disk in case the user goes back to a picture


def use_stock_clip(project_id: str, number: int, query: str) -> None:
    """Find a real video clip for words the user chose, for any beat (also one that got a picture because no clip was found). Raises ValueError with what to do next."""
    config = get_config()
    query = re.sub(r"\s+", " ", query).strip()[:60]
    if not query:
        raise ValueError("Write one or two English words for the clip, for example: old book")
    if not config.stock_clips_configured:
        raise ValueError("Enable Pixabay or Coverr in STOCK_ALLOWED_LICENSES and configure its API key in .env")
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    _beat(script, number)
    folder = stock_dir(project_id)
    folder.mkdir(exist_ok=True)
    temp = folder / f"_new_{number:03d}.mp4"
    try:
        info = _fetch_stock_clip(config, query, temp)
    except Exception as exc:
        raise ValueError(f"The clip could not be downloaded right now ({str(exc)[:100]}). Try again in a minute.") from exc
    if info is None:
        temp.unlink(missing_ok=True)
        temp.with_suffix(".json").unlink(missing_ok=True)
        raise ValueError(f"No good clip was found for \"{query}\". Try one or two different, simpler English words (for example: ruins, clouds, brain).")
    target = folder / f"beat_{number:03d}.mp4"
    temp.replace(target)
    temp.with_suffix(".json").unlink(missing_ok=True)
    (folder / f"beat_{number:03d}.json").write_text(json.dumps({**info, "file": target.name}, ensure_ascii=False), encoding="utf-8")
    _use_clip(project_id, script, number, query)


def upload_clip(project_id: str, number: int, data: bytes) -> None:
    """Use the user's own video for one beat (any video FFmpeg can read; it is made into a 1080p mp4 and plays on the studio TV)."""
    config = get_config()
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    _beat(script, number)
    folder = stock_dir(project_id)
    folder.mkdir(exist_ok=True)
    incoming = folder / f"_upload_{number:03d}.tmp"
    incoming.write_bytes(data)
    target = folder / f"beat_{number:03d}.mp4"
    try:
        result = subprocess.run(
            [config.ffmpeg_executable, "-y", "-loglevel", "error", "-i", str(incoming), "-an", "-vf", "scale='min(1920,iw)':-2,format=yuv420p",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(target)],
            capture_output=True, text=True, timeout=600, check=False,
        )
    finally:
        incoming.unlink(missing_ok=True)
    if result.returncode != 0 or not target.is_file():
        target.unlink(missing_ok=True)
        raise ValueError(f"That file is not a readable video: {result.stderr[-160:]}")
    (folder / f"beat_{number:03d}.json").write_text(json.dumps({"query": "my own video", "user": "", "own": True, "file": target.name, "crop": stock_video.detect_bars(config.ffmpeg_executable, target)}, ensure_ascii=False), encoding="utf-8")
    _use_clip(project_id, script, number, "my own video")


def stock_to_picture(project_id: str, number: int) -> None:
    """Show a cartoon picture instead of the video clip of this beat (the next run makes the picture)."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    beat = _beat(script, number)
    beat["media"], beat["stock_query"] = "image", ""
    write_script_file(project_id, script)
    for suffix in (".mp4", ".jpg", ".json"):
        (stock_dir(project_id) / f"beat_{number:03d}{suffix}").unlink(missing_ok=True)
    (project_dir(project_id) / "final.mp4").unlink(missing_ok=True)


def upload_picture(project_id: str, number: int, data: bytes) -> None:
    """Use the user's own picture for one beat: any picture FFmpeg can read, cropped to 16:9."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    _beat(script, beat_of(number))
    root = project_dir(project_id)
    folder = root / "images"
    folder.mkdir(exist_ok=True)
    incoming = folder / f"upload_{number:03d}.tmp"
    incoming.write_bytes(data)
    width, height = frame_size(state_or_empty(project_id))  # cropped to 16:9, or to 9:16 for a Short
    try:
        result = subprocess.run(
            [get_config().ffmpeg_executable, "-y", "-loglevel", "error", "-i", str(incoming), "-vf", f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
             "-frames:v", "1", "-q:v", "2", "-f", "image2", str(folder / image_name(number))],
            capture_output=True, text=True, timeout=120, check=False,
        )
    finally:
        incoming.unlink(missing_ok=True)
    if result.returncode != 0:
        raise ValueError(f"That file is not a readable picture: {result.stderr[-200:]}")
    drop_plates(root, image_name(number))  # its layers belonged to the old picture
    picture_check.forget(root, image_name(number), accept=True)  # the user's own picture is not judged
    (root / "final.mp4").unlink(missing_ok=True)


def redo_voice(project_id: str, index: int) -> None:
    """Throw one voice part away; the next run records it again (the other parts are kept)."""
    if index not in {block["index"] for block in read_state(project_id).get("voice_blocks", [])}:
        raise IndexError(index)
    root = project_dir(project_id)
    for path in (root / "audio").glob(f"block_{index:03d}.*"):
        path.unlink(missing_ok=True)
    (root / "final.mp4").unlink(missing_ok=True)


def voice_file(project_id: str, index: int) -> Path:
    for block in read_state(project_id).get("voice_blocks", []):
        if block["index"] == index:
            path = project_dir(project_id) / "audio" / Path(block["file"]).name
            if path.is_file():
                return path
    raise FileNotFoundError(index)


def update_beat(project_id: str, number: int, changes: dict) -> dict:
    """Edit one beat's narration, picture prompt or character action. A changed picture is deleted so it is made again."""
    script = read_script(project_id)
    if script is None:
        raise FileNotFoundError("The script is not written yet")
    root = project_dir(project_id)
    count = 0
    for section in script["sections"]:
        for beat in section["beats"]:
            count += 1
            if count != number:
                continue
            for key in ("text", "image_prompt", "bink", "delivery"):
                if isinstance(changes.get(key), str) and changes[key].strip():
                    beat[key] = re.sub(r"\s+", " ", changes[key]).strip()
            if "impact" in changes:
                beat["impact"] = bool(changes["impact"])
            if any(isinstance(changes.get(key), str) and changes[key].strip() for key in ("text", "image_prompt", "bink")):
                script.pop("continuity", None)  # the story changed: its continuity is worked out again before the next picture
            write_script_file(project_id, script)
            if "text" in changes:
                (root / production_quality.QUALITY_FILE).unlink(missing_ok=True)
                write_state(project_id, quality_score=None, quality_passed=False)
            if "image_prompt" in changes or "bink" in changes:
                (root / "images" / image_name(number)).unlink(missing_ok=True)
                drop_plates(root, image_name(number))
                (root / "images" / image_name(number + SECOND)).unlink(missing_ok=True)
            (root / "final.mp4").unlink(missing_ok=True)
            return beat
    raise IndexError(number)


# ---------------------------------------------------------------- topics and the weekly run
def topic_agent() -> StoryAgent:
    config = get_config()
    return StoryAgent(config.gemini_api_key, config.gemini_text_model, config.groq_api_key, config.groq_model)


def made_topics() -> list[str]:
    return [state.get("topic", "") for state in (json.loads((path / "state.json").read_text(encoding="utf-8")) for path in root_dir().iterdir() if (path / "state.json").is_file())]


IDEA_ROUNDS = 2  # rounds of new ideas when too few of them score well
IDEAS_WANTED = 6


def topics(refresh: bool = False, short: bool = False) -> list[dict]:
    """Topic ideas that are worth making: the model suggests candidates, each is scored on real YouTube data for its format (Shorts or long videos),
    and only the ones at or above topic_intelligence.MIN_SCORE are offered, best first, with their score. Kept for the day."""
    config = get_config()
    path = root_dir() / ("topic_ideas_short.json" if short else "topic_ideas.json")
    today = date.today().isoformat()
    if not refresh and path.is_file():
        cached = json.loads(path.read_text(encoding="utf-8"))
        if cached.get("date") == today and cached.get("language") == config.explainer_language and cached.get("scored"):
            return cached.get("ideas", [])
    agent = topic_agent()
    avoid = made_topics()
    kept: list[dict] = []
    seen: list[str] = []
    for _ in range(IDEA_ROUNDS):
        candidates = topic_ideas(agent, config.explainer_niche, avoid + seen, config.explainer_language, count=12, short=short)
        for idea in candidates:
            if idea["title"].casefold() in {title.casefold() for title in seen}:
                continue  # the model repeated an idea: it is scored and shown once
            seen.append(idea["title"])
            score = topic_intelligence.quick_score(f"{idea['title']}. {idea['hook']}", short, idea.get("search", ""))
            if score["scores"]["opportunity"] >= topic_intelligence.MIN_SCORE:
                kept.append({**idea, "score": score["scores"]["opportunity"], "verdict": score["verdict"], "scores": score["scores"]})
        if len(kept) >= IDEAS_WANTED:
            break
    kept.sort(key=lambda item: item["score"], reverse=True)
    path.write_text(json.dumps({"date": today, "language": config.explainer_language, "scored": True, "checked": len(seen), "ideas": kept[:10]}, ensure_ascii=False, indent=1), encoding="utf-8")
    return kept[:10]


def auto_run(force: bool = False) -> dict:
    """Prepare a script for review from a fresh topic, unless a project was started in the last five days."""
    for item in list_projects():
        created = datetime.fromisoformat(item["created_at"]) if item.get("created_at") else None
        if not force and created and datetime.now(timezone.utc) - created < timedelta(days=5):
            return {"started": False, "reason": f"{item['id']} was started less than five days ago"}
    config = get_config()
    ideas = topics()
    if not ideas:
        raise RuntimeError("No topic ideas could be made")
    idea = ideas[0]
    project = create(f"{idea['title']}. {idea['hook']}".strip(), config.explainer_minutes)
    return {"started": True, "id": project["id"], "topic": idea["title"]}


# ---------------------------------------------------------------- resuming
def resume_due() -> list[str]:
    """Restart paused projects whose quota may have come back, and projects that were running when the server stopped."""
    resumed = []
    now = datetime.now(timezone.utc)
    for item in list_projects():
        if item["id"] in _running:
            continue
        try:
            state = read_state(item["id"])
        except (OSError, ValueError):  # a damaged project is skipped; the others still continue
            continue
        if state.get("status") == "paused":
            try:
                due = datetime.fromisoformat(state["resume_after"]) if state.get("resume_after") else now
                if due.tzinfo is None:
                    due = due.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
            if due <= now and start(item["id"]):
                resumed.append(item["id"])
        elif state.get("status") in ACTIVE:  # left over from a stopped server
            restart = start_package if state.get("kit_busy") else start
            if restart(item["id"]):
                resumed.append(item["id"])
    try:  # the vertical Shorts of the long videos wait for the same daily limits
        from . import vertical
        vertical.resume_due()
    except Exception:
        pass
    return resumed


_scheduler: threading.Thread | None = None


def start_scheduler(interval_seconds: int = 120) -> None:
    global _scheduler
    if _scheduler and _scheduler.is_alive():
        return

    def loop() -> None:
        while True:
            try:
                resume_due()
            except Exception:  # a bad state file must not stop the scheduler
                pass
            time.sleep(interval_seconds)

    _scheduler = threading.Thread(target=loop, name="explainer-scheduler", daemon=True)
    _scheduler.start()


# ---- publishing: what will really go to YouTube (the user's edits win over the written kit) ----

def publish_path(project_id: str) -> Path:
    return project_dir(project_id) / "publish.json"


def default_publish(meta: dict) -> dict:
    hashtags = " ".join(meta.get("hashtags", [])[:5])
    description = meta.get("description", "").rstrip()
    if hashtags and hashtags not in description:
        description = f"{description}\n\n{hashtags}"
    return {"title": (meta.get("titles") or [""])[0], "description": description, "tags": meta.get("tags", [])}


def read_publish(project_id: str) -> dict:
    """The title, description and tags that the Publish button will use."""
    meta_file = metadata_path(project_dir(project_id))
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
    saved = json.loads(publish_path(project_id).read_text(encoding="utf-8")) if publish_path(project_id).is_file() else {}
    choice = {**default_publish(meta), **saved}
    infos = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(stock_dir(project_id).glob("beat_*.json"))] if stock_dir(project_id).is_dir() else []
    lines = []
    people = sorted({info["user"] for info in infos if info.get("kind") != "image" and info.get("user")
                     and info.get("source", "pixabay") == "pixabay"})
    if people:
        lines.append("Stock footage: Pixabay (" + ", ".join(people) + ")")
    for info in infos:
        if info.get("kind") == "image":
            credit = f"Image: \"{info.get('title', '')}\""
            if info.get("user"):
                credit += f" by {info['user']}"
            credit += f" ({info.get('license', '')})"
            links = [value for value in (info.get("page"), info.get("license_url")) if value]
            lines.append(", ".join([credit, *links]))
        elif info.get("source") == "coverr":
            creator = f" by {info['user']} ({info['creator_page']})" if info.get("user") and info.get("creator_page") else ""
            lines.append(f"Stock footage: \"{info.get('title') or 'Video'}\"{creator} on Coverr — {info.get('page', '')} — https://coverr.co/")
    music_file = project_dir(project_id) / "audio" / "music_used.json"
    tracks = json.loads(music_file.read_text(encoding="utf-8")) if music_file.is_file() else []
    if tracks:
        lines.append("Music: " + ", ".join(Path(name).stem for name in tracks))
    script = read_script(project_id) or {}
    if script.get("health"):
        lines.append("This video is for education only and is not medical advice. Please talk to a doctor about your own health.")
    return _with_publish_credits(choice, lines)


def _with_publish_credits(choice: dict, lines: list[str]) -> dict:
    description = choice["description"].rstrip()
    missing = [line for line in dict.fromkeys(lines) if line not in description.splitlines()]
    if missing:
        choice["description"] = "\n\n".join(filter(None, (description, "\n".join(missing))))
    return choice


def save_publish(project_id: str, **changes) -> dict:
    data = {**read_publish(project_id), **{key: value for key, value in changes.items() if value is not None}}
    data["tags"] = [tag.strip().lstrip("#") for tag in data["tags"] if tag.strip()]
    publish_path(project_id).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return read_publish(project_id)


def regenerate_text(project_id: str, part: str) -> dict:
    """Write new titles, a new description or new tags (one model call, using the saved research). The thumbnails are left alone."""
    if part not in ("titles", "description", "tags"):
        raise ValueError("part must be titles, description or tags")
    config = get_config()
    root = project_dir(project_id)
    script = read_script(project_id) or {}
    research_file = root / "research.json"
    data = json.loads(research_file.read_text(encoding="utf-8")) if research_file.is_file() else {"seeds": [], "suggestions": [], "videos": [], "common_tags": [], "error": ""}
    fresh = build_metadata(script, brief(data), config.explainer_language, config.explainer_character_name, chapters(script, load_timeline(project_id)), data, no_character=not channels.has_character(state_or_empty(project_id)))
    meta_file = metadata_path(root)
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else fresh.model_dump()
    if part == "titles":
        meta["titles"], meta["title_notes"] = fresh.titles, fresh.title_notes
    elif part == "description":
        meta["description"], meta["hashtags"], meta["pinned_comment"] = fresh.description, fresh.hashtags, fresh.pinned_comment
    else:
        meta["tags"] = fresh.tags
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    saved = json.loads(publish_path(project_id).read_text(encoding="utf-8")) if publish_path(project_id).is_file() else {}
    for key in {"titles": ("title",), "description": ("description",), "tags": ("tags",)}[part]:
        saved.pop(key, None)  # the new text replaces the old choice; the user can edit it again
    publish_path(project_id).write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**read_publish(project_id), "titles": meta["titles"], "title_notes": meta.get("title_notes", [])}
