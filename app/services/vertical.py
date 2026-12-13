"""Vertical (9:16) Shorts made from a long video, in the Long videos section, next to the long video itself.

Two kinds:
  - the TRAILER: a suspense teaser of 35 to 50 seconds. A small model picks the hook and the most surprising moments of the long video in story order,
    keeps the final answer back and ends on an unanswered question; then an end card says "the whole story is in the full video on the channel".
  - a PART: the lines of one part of the story (up to 50 seconds), cut where it still holds the viewer, with the same end card.
Both use the REAL narration of the long video (the same voice, the same words and timing, cut line by line), new pictures drawn natively in 9:16 from the lines'
own picture notes (the story's people are kept the same with their character sheets), and the music and sounds of the story.

A Short is a small project in <long video>/shorts/<id>/ with its own state: pictures, an approval of the pictures, then the render. Nothing is uploaded unless the user presses Upload."""
import json
import re
import threading
import wave
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from ..config import get_config
from . import cast as casting
from . import explainer as ex
from . import continuity, editing_director, foley
from .cloudflare_images import CloudflareImages, ImageFlagged, ImageQuotaExhausted
from .explainer_story import flat_beats
from .sound_design import SoundDesigner
from .video_editor import Shot, VideoEditor, _run

MAX_SECONDS = 50.0
MIN_BEATS = 4
END_CARD_SECONDS = 3.6
GAP = 0.14  # silence between two cut lines
LEAD = 0.3
RESOLUTION = "1080x1920"
V_LOOKS = ((1.0, 0.5, 0.5), (1.22, 0.5, 0.38), (1.12, 0.5, 0.64))  # (zoom, focus x, focus y) of the shots of a tall picture
SHOT_SECONDS = 3.0
_lock = threading.Lock()
_running: set[str] = set()
ACTIVE = ("queued", "running")


# ---------------------------------------------------------------- storage
def shorts_dir(project_id: str) -> Path:
    return ex.project_dir(project_id) / "shorts"


def short_dir(project_id: str, short_id: str) -> Path:
    if not re.fullmatch(r"s\d{3}", short_id):
        raise ValueError("Invalid Short identifier")
    return shorts_dir(project_id) / short_id


def read_short(project_id: str, short_id: str) -> dict:
    path = short_dir(project_id, short_id) / "state.json"
    if not path.is_file():
        raise FileNotFoundError(short_id)
    return json.loads(path.read_text(encoding="utf-8"))


def write_short(project_id: str, short_id: str, **changes) -> dict:
    with _lock:
        path = short_dir(project_id, short_id) / "state.json"
        state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        state.update(changes)
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        return state


def list_shorts(project_id: str) -> list[dict]:
    root = shorts_dir(project_id)
    found = []
    for path in sorted(root.glob("s*/state.json")) if root.is_dir() else []:
        state = json.loads(path.read_text(encoding="utf-8"))
        found.append({key: state.get(key) for key in ("id", "kind", "title", "status", "stage", "progress", "message", "gate", "beats", "created_at", "section", "youtube")})
    return found


def new_short_id(project_id: str) -> str:
    taken = [int(p.name[1:]) for p in shorts_dir(project_id).glob("s*") if p.name[1:].isdigit()] if shorts_dir(project_id).is_dir() else []
    return f"s{max(taken, default=0) + 1:03d}"


def image_file(project_id: str, short_id: str, number: int) -> Path:
    return short_dir(project_id, short_id) / "images" / f"beat_{number:03d}.jpg"


# ---------------------------------------------------------------- choosing the lines
def span_of(timeline: dict, number: int) -> tuple[float, float]:
    """The part of the long voice that really speaks this line (a little air at both ends; never into the next line)."""
    span = timeline["beats"][number]
    words = span.get("words", [])
    start = max(span["start"], words[0]["start"] - 0.06) if words else span["start"]
    end = min(span["end"], words[-1]["end"] + 0.3) if words else span["end"]
    return round(start, 3), round(max(end, start + 0.4), 3)


def seconds_of(timeline: dict, numbers: list[int]) -> float:
    return sum(span_of(timeline, n)[1] - span_of(timeline, n)[0] for n in numbers) + GAP * max(0, len(numbers) - 1) + LEAD


class TrailerPlan(BaseModel):
    title: str = ""
    tease: str = ""
    beats: list[int] = []


PLAN_PROMPT = """You cut a 9:16 TEASER (trailer) Short from a long explainer video, to bring viewers to the full video on the channel. You get the video's lines as: number | seconds | text.
Choose 6 to 9 lines IN STORY ORDER that together last 35 to 50 seconds. The teaser must:
- open with the strongest hook (usually line 1 or 2);
- build suspense in an order that raises curiosity, like a movie trailer: prefer the story SCENES and the dialogue lines (a character speaking, a strange moment), the most surprising claim, and a turning point; skip dry statistics, dates, names of researchers and sources;
- NEVER contain the final answer or the payoff of the video (the last part): that must stay unanswered;
- END on a line that raises a question or a cliffhanger, so the viewer wants the full video.
Also return `title`: a curiosity title of at most 60 characters in Hinglish (Roman letters, no ALL CAPS) that does not reveal the answer, and `tease`: one short Hinglish line (at most 8 words) for the end card, for example "Poori kahani channel par". Reply with JSON only: {"title": "", "tease": "", "beats": [1, 2]}"""


def fallback_trailer(script: dict, timeline: dict) -> list[int]:
    """Rules instead of the model: the hook, the biggest moments of the middle parts, and a question near the end (never the last part's answer)."""
    beats = flat_beats(script)
    last_section = len(script["sections"]) - 1
    chosen = [b["number"] for b in beats[:2]]
    for section in range(1, last_section):
        pool = [b for b in beats if b["section"] == section]
        pick = next((b for b in pool if b.get("show_label")), None) or next((b for b in pool if b.get("impact")), None) or (pool[1] if len(pool) > 1 else None)
        if pick and pick["number"] not in chosen:
            chosen.append(pick["number"])
    questions = [b["number"] for b in beats if b["section"] < last_section and b["text"].rstrip().endswith(("?", "？")) and b["number"] > chosen[-1]]
    if questions:
        chosen.append(questions[-1])
    return trim_to_fit(sorted(set(chosen)), timeline)


def trim_to_fit(numbers: list[int], timeline: dict) -> list[int]:
    """Drop lines from the middle (never the first, never the last) until the teaser is short enough."""
    numbers = list(numbers)
    while len(numbers) > MIN_BEATS and seconds_of(timeline, numbers) > MAX_SECONDS:
        numbers.pop(max(1, len(numbers) // 2 - 1))
    return numbers


def plan_trailer(script: dict, timeline: dict, providers) -> dict:
    """{'title', 'tease', 'beats'}: the model's choice when it is valid, otherwise the rules."""
    from .llm import ask_json
    beats = flat_beats(script)
    valid = {b["number"] for b in beats if b["number"] in timeline["beats"]}
    lines = "\n".join(f"{b['number']} | {span_of(timeline, b['number'])[1] - span_of(timeline, b['number'])[0]:.1f}s | {' '.join(b['text'].split())[:200]}" for b in beats if b["number"] in valid)
    plan = TrailerPlan()
    try:
        for _ in range(3):
            try:
                plan = TrailerPlan.model_validate_json(ask_json(providers, PLAN_PROMPT, f"VIDEO: {script.get('title', '')}\n{lines}", TrailerPlan.model_json_schema()))
                break
            except (RuntimeError, ValueError):
                continue
    except Exception:
        plan = TrailerPlan()
    numbers = sorted({n for n in plan.beats if n in valid})
    last_part = {b["number"] for b in beats if b["section"] == len(script["sections"]) - 1}
    numbers = [n for n in numbers if n not in last_part]  # the final answer stays back
    numbers = trim_to_fit(numbers, timeline) if len(numbers) >= MIN_BEATS else fallback_trailer(script, timeline)
    title = " ".join(plan.title.split())[:80] or script.get("title_hindi") or script.get("title", "")
    return {"title": title, "tease": " ".join(plan.tease.split())[:60] or "Poori kahani channel par", "beats": numbers}


def plan_part(script: dict, timeline: dict, section: int) -> dict:
    """The lines of one part of the story, from its start, as many as fit into 50 seconds."""
    if not 0 <= section < len(script["sections"]):
        raise IndexError(section)
    numbers = [b["number"] for b in flat_beats(script) if b["section"] == section and b["number"] in timeline["beats"]]
    chosen: list[int] = []
    for number in numbers:
        if seconds_of(timeline, [*chosen, number]) > MAX_SECONDS and len(chosen) >= MIN_BEATS:
            break
        chosen.append(number)
    return {"title": script["sections"][section].get("heading", script.get("title", "")), "tease": "Poori kahani channel par", "beats": chosen}


# ---------------------------------------------------------------- pictures
def portrait_prompt(script: dict, beat: dict, variant: int, people_text: str, theme: str = "") -> str:
    prompt = ex.build_image_prompt({**beat, "variant": variant}, script["setting"], get_config().explainer_character_look, False, people_text, style=ex.visual_themes.style_text(theme, True))
    return prompt.replace("Wide 16:9 landscape composition.", "Tall 9:16 portrait composition: the main subject large in the middle of the frame, room above and below, filling the whole tall frame.")


def stage_images(project_id: str, short_id: str, script: dict) -> None:
    """Draw the missing 9:16 pictures (the story's people keep their look through their character sheets). A used-up daily limit pauses the Short."""
    config = get_config()
    short = read_short(project_id, short_id)
    root = ex.project_dir(project_id)
    reference = Path(config.explainer_character_image)
    client = CloudflareImages(config.cloudflare_account_id, config.cloudflare_api_token, config.cloudflare_image_model, 768, 1344)
    beats = {b["number"]: b for b in flat_beats(script)}
    todo = [n for n in short["beats"] if not image_file(project_id, short_id, n).is_file()]
    total, done = len(short["beats"]), len(short["beats"]) - len(todo)
    namer = ex.sheet_namer()
    for number in todo:
        write_short(project_id, short_id, stage="images", message=f"Drawing picture {done + 1} of {total} (tall 9:16)", progress=5 + round(55 * done / max(total, 1)), images={"done": done, "total": total})
        beat = beats[number]
        people = casting.people_in_picture(script, beat)
        close_up = ex.is_fear_moment(beat, "x" if people else "") or "close" in beat.get("image_prompt", "").lower()
        sheets = [ref for ref in (casting.pick_reference(root, person, continuity.face_of(script, number, person["name"]) or beat.get("delivery", ""),
                                                         continuity.body_of(script, number, person["name"]) or beat.get("image_prompt", ""), close_up, namer)
                                  for person in people) if ref]  # ONE drawing of each person's sheet (the face or pose this moment needs), never the whole sheet
        with_bink = beat.get("bink", "none") != "none" and reference.is_file()
        bink_reference = ex.bink_pose(beat.get("bink", ""), beat.get("delivery", ""), beat.get("image_prompt", "")) if with_bink else None
        variant = short.get("variants", {}).get(str(number), 0)
        target = image_file(project_id, short_id, number)
        target.parent.mkdir(parents=True, exist_ok=True)
        text = casting.prompt_part(people, bool(sheets))
        try:
            try:
                client.generate(portrait_prompt(script, beat, variant, text, ex.project_theme(ex.state_or_empty(project_id))), target, bink_reference if with_bink else (sheets[0] if sheets else None), *([sheets if with_bink else sheets[1:]] if sheets else []))
            except ImageFlagged:  # the filter dislikes this picture: the same scene without the mascot
                client.generate(portrait_prompt(script, {**beat, "bink": "none"}, variant, text, ex.project_theme(ex.state_or_empty(project_id))), target, sheets[0] if sheets else None, *([sheets[1:]] if sheets else []))
        except ImageQuotaExhausted as exc:
            raise Paused("Cloudflare's free daily limit for pictures is used up. This Short continues by itself after the reset (05:30 India time).", ex.next_midnight_utc()) from exc
        done += 1
    write_short(project_id, short_id, images={"done": total, "total": total})


class Paused(Exception):
    def __init__(self, message: str, resume_after: datetime) -> None:
        super().__init__(message)
        self.message, self.resume_after = message, resume_after


# ---------------------------------------------------------------- the render
def read_pcm(path: Path) -> tuple[bytes, int]:
    with wave.open(str(path), "rb") as handle:
        return handle.readframes(handle.getnframes()), handle.getframerate()


def cut_voice(project_id: str, numbers: list[int], timeline: dict, destination: Path) -> tuple[dict, float]:
    """The narration of these lines, cut out of the long voice and joined (with the words' times moved to the new clock). Returns (timeline of the Short, seconds of speech)."""
    pcm, rate = read_pcm(ex.project_dir(project_id) / "audio" / "voice.wav")
    frames = bytearray(b"\x00\x00" * round(LEAD * rate))
    spans: dict[int, dict] = {}
    for position, number in enumerate(numbers):
        start, end = span_of(timeline, number)
        if position:
            frames.extend(b"\x00\x00" * round(GAP * rate))
        offset = len(frames) / 2 / rate
        frames.extend(pcm[round(start * rate) * 2:round(end * rate) * 2])
        words = []
        for word in timeline["beats"][number].get("words", []):
            if start - 0.06 <= word["start"] <= end + 0.05:
                words.append({**word, "start": word["start"] - start + offset, "end": min(word["end"], end) - start + offset})
        spans[number] = {"start": offset, "end": len(frames) / 2 / rate, "words": words}
    seconds = len(frames) / 2 / rate
    frames.extend(b"\x00\x00" * round((0.5 + END_CARD_SECONDS) * rate))  # a breath, then the end card is silent for the voice (the music goes on)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(bytes(frames))
    return {"total": len(frames) / 2 / rate, "beats": spans}, seconds


def end_card(image: Path, lines: list[str], destination: Path) -> None:
    """The last picture, blurred and darkened, with the words that send the viewer to the full video."""
    from .explainer_package import ACCENTS
    config = get_config()
    width, height = (int(v) for v in RESOLUTION.split("x"))
    size = int(min(150, (width * 0.86) / (0.47 * max(len(line) for line in lines))))
    body = r"\N".join((r"{\c" + ACCENTS["yellow"] + "}" + line) if i == len(lines) - 1 else line for i, line in enumerate(lines))
    ass = destination.with_suffix(".ass")
    ass.write_text("\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: T,Anton,{size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,{max(6, size // 14)},4,5,60,60,0,1", "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", f"Dialogue: 0,0:00:00.00,0:00:10.00,T,,0,0,0,,{body}"]), encoding="utf-8-sig")
    fonts = Path(config.thumbnail_fonts_dir) if Path(config.thumbnail_fonts_dir).is_dir() else Path(config.fonts_dir)
    escape = lambda path: path.as_posix().replace(":", r"\:").replace("'", r"\'")  # noqa: E731
    chain = (f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},gblur=sigma=28,eq=brightness=-0.18:saturation=1.1,"
             f"ass='{escape(ass)}':fontsdir='{escape(fonts)}'")
    try:
        _run([config.ffmpeg_executable, "-y", "-i", str(image), "-vf", chain, "-frames:v", "1", "-q:v", "3", str(destination)], "End card")
    finally:
        ass.unlink(missing_ok=True)


def make_shots(short: dict, project_id: str, short_timeline: dict, script: dict) -> list[Shot]:
    beats = {b["number"]: b for b in flat_beats(script)}
    shots: list[Shot] = []
    for number in short["beats"]:
        span = short_timeline["beats"][number]
        duration = span["end"] - span["start"]
        parts = max(1, min(len(V_LOOKS), round(duration / SHOT_SECONDS)))
        while parts > 1 and duration / parts < 1.8:
            parts -= 1
        for part in range(parts):
            start = span["start"] + duration * part / parts
            end = span["start"] + duration * (part + 1) / parts
            zoom, focus_x, focus_y = V_LOOKS[part % len(V_LOOKS)]
            shots.append(Shot(
                number=len(shots) + 1, image=image_file(project_id, short["id"], number), start=start, duration=end - start, punch_in=part > 0, new_picture=part == 0,
                impact=bool(beats[number].get("impact")) and part == 0, beat=number, zoom=zoom, focus_x=focus_x, focus_y=focus_y,
                words=[w for w in span["words"] if start <= w["start"] < end or (part == parts - 1 and w["start"] >= end)],
            ))
    if shots:  # the first shot starts at 0 and the last one runs to the end of the speech
        shots[0].duration += shots[0].start
        shots[0].start = 0.0
    return shots


def render(project_id: str, short_id: str, script: dict, timeline: dict) -> Path:
    config = get_config()
    short = read_short(project_id, short_id)
    root = ex.project_dir(project_id)
    folder = short_dir(project_id, short_id)
    work = folder / "work"
    work.mkdir(exist_ok=True)
    write_short(project_id, short_id, stage="sound", progress=62, message="Cutting the voice and composing the sound")
    beats = flat_beats(script)
    short_timeline, speech_seconds = cut_voice(project_id, short["beats"], timeline, work / "voice.wav")
    plan = (foley.read_plan(root / "audio") or {}).get("beats", [])
    events, beds = foley.schedule([entry for entry in plan if entry["beat"] in short["beats"]], {"total": short_timeline["total"], "beats": short_timeline["beats"]})
    track = None
    if config.explainer_sound_effects and config.explainer_situational_sfx and (events or beds):
        try:
            track = foley.render(events, beds, short_timeline["total"], Path(config.sfx_dir), config.ffmpeg_executable, zlib.crc32(short_id.encode()) & 0xFFFF, synth=config.explainer_synth_sfx)
        except Exception:
            track = None
    shots = make_shots(short, project_id, short_timeline, script)
    selected_beats = [beat for beat in beats if beat["number"] in short["beats"]]
    edit_plan = editing_director.load_or_create(folder, selected_beats, short_timeline)
    editing_director.apply(shots, edit_plan)
    ex.apply_depth(project_id, script, selected_beats, shots, vertical=True)  # the end card is added below, after this: it is text and stays flat
    write_short(project_id, short_id, editing_summary=edit_plan["summary"])
    last = short["beats"][-1]
    card = work / "end_card.jpg"
    end_card(image_file(project_id, short_id, last), card_lines(short.get("tease", "")), card)
    end_start = speech_seconds + 0.5
    shots[-1].duration = max(0.4, end_start - shots[-1].start)
    shots.append(Shot(number=len(shots) + 1, image=card, start=end_start, duration=END_CARD_SECONDS, new_picture=True, beat=last))
    mood = script["sections"][short["section"]].get("mood", "dark") if short.get("kind") == "part" and short.get("section") is not None else "dark"
    designer = SoundDesigner(config.ffmpeg_executable, config.music_dir)
    audio = designer.mix(
        work / "voice.wav", work / "mix.wav", duration=short_timeline["total"], cuts=[s.start for s in shots[1:] if s.new_picture], accents=[s.start for s in shots if s.impact] + [end_start],
        tense_spans=[(0.0, speech_seconds)], mood=mood, accent="boom", work_dir=work, seed=7, with_effects=config.explainer_sound_effects, foley=track,
    )
    write_short(project_id, short_id, stage="rendering", progress=75, message=f"Rendering the Short ({len(shots)} shots)")
    editor = VideoEditor(config.ffmpeg_executable, config.ffprobe_executable, Path(config.fonts_dir))
    final, duration = editor.render(title="", shots=shots, audio=audio, resolution=RESOLUTION, project_root=folder)
    write_short(project_id, short_id, duration=round(duration, 1), music=[Path(name).stem for name in getattr(designer, "last_tracks", [])])
    return final


def card_lines(tease: str) -> list[str]:
    """The words of the end card: a question that stays open, then where the answer is."""
    words = [w for w in re.sub(r"[^\w\s]", " ", tease.upper()).split() if w]
    first = " ".join(words[:3]) if words and "CHANNEL" not in words and "VIDEO" not in words else "POORI KAHANI?"
    return [first, "POORA VIDEO", "CHANNEL PAR"]


# ---------------------------------------------------------------- publishing text
def default_publish(project_id: str, short: dict, script: dict) -> dict:
    long_state = ex.read_state(project_id)
    link = (long_state.get("youtube") or {}).get("url") or ""
    title = short["title"] if "#shorts" in short["title"].lower() else f"{short['title'][:88]} #Shorts"
    words = [w for w in re.sub(r"[^\w\s]", " ", f"{short['title']} {script.get('title', '')}".lower()).split() if len(w) > 3][:8]
    where = f"Poora video yahan dekhiye: {link}" if link else "Poora video channel par hai (video upload hone ke baad yahan uska link lagayiye)."
    description = f"{short.get('tease') or 'Poori kahani channel par'}\n\n{where}\n\nAisi aur kahaniyon ke liye subscribe kijiye.\n\n#Shorts"
    return {"title": title[:100], "description": description, "tags": ["shorts", *dict.fromkeys(words)]}


# ---------------------------------------------------------------- running
def run(project_id: str, short_id: str) -> None:
    try:
        short = read_short(project_id, short_id)
        script, timeline = ex.read_script(project_id), ex.load_timeline(project_id)
        write_short(project_id, short_id, status="running", error=None, resume_after=None, gate=None)
        stage_images(project_id, short_id, script)
        if not short.get("approved"):
            write_short(project_id, short_id, status="awaiting_approval", stage="pictures", gate="images", auto_approve=False, progress=60, message="Look at the pictures. Make a new one if you do not like it, then approve to make the Short.")
            return
        with ex._render_slot:
            render(project_id, short_id, script, timeline)
        write_short(project_id, short_id, status="completed", stage="completed", gate=None, progress=100, message="The Short is ready", final="final.mp4")
    except Paused as pause:
        write_short(project_id, short_id, status="paused", message=pause.message, resume_after=pause.resume_after.isoformat())
    except Exception as exc:  # the job boundary: the exact reason for the page
        write_short(project_id, short_id, status="failed", message=str(exc)[:400], error=str(exc)[:400])


def start(project_id: str, short_id: str) -> bool:
    key = f"{project_id}/{short_id}"
    with _lock:
        if key in _running:
            return False
        _running.add(key)
    write_short(project_id, short_id, status="queued", message="Waiting to start")

    def job() -> None:
        try:
            with ex._one_at_a_time.turn(key):
                run(project_id, short_id)
        finally:
            with _lock:
                _running.discard(key)

    threading.Thread(target=job, name=f"short-{key}", daemon=True).start()
    return True


def create(project_id: str, kind: str, section: int | None = None) -> dict:
    if kind not in ("trailer", "part"):
        raise ValueError("A Short is a trailer or a part of the story")
    script = ex.read_script(project_id)
    timeline_file = ex.project_dir(project_id) / "audio" / "timeline.json"
    if script is None or not timeline_file.is_file() or not (ex.project_dir(project_id) / "audio" / "voice.wav").is_file():
        raise ValueError("The voice of the long video is not finished yet. A Short is cut from it, so make the voice first.")
    timeline = ex.load_timeline(project_id)
    if kind == "part":
        if section is None:
            raise ValueError("Choose the part of the story")
        plan = plan_part(script, timeline, section)
    else:
        plan = plan_trailer(script, timeline, ex._quick_providers(get_config()))
    if len(plan["beats"]) < 2:
        raise ValueError("Not enough lines to make a Short from")
    short_id = new_short_id(project_id)
    short_dir(project_id, short_id).mkdir(parents=True)
    state = write_short(project_id, short_id, id=short_id, kind=kind, section=section, title=plan["title"], tease=plan["tease"], beats=plan["beats"], seconds=round(seconds_of(timeline, plan["beats"]), 1),
                        auto_approve=False, approved=False, variants={}, status="queued", stage="queued", progress=0, message="Waiting to start", created_at=datetime.now(timezone.utc).isoformat())
    start(project_id, short_id)
    return state


def approve(project_id: str, short_id: str) -> dict:
    short = read_short(project_id, short_id)
    if short.get("status") != "awaiting_approval":
        raise ValueError("The Short is not waiting for an approval")
    write_short(project_id, short_id, approved=True, gate=None)
    start(project_id, short_id)
    return read_short(project_id, short_id)


def new_picture(project_id: str, short_id: str, number: int) -> dict:
    """Draw one picture again (a different look) when the Short waits for its pictures to be approved."""
    short = read_short(project_id, short_id)
    if number not in short["beats"] or short.get("status") in ACTIVE:
        raise ValueError("That picture cannot be changed now")
    variants = {**short.get("variants", {}), str(number): short.get("variants", {}).get(str(number), 0) + 1}
    image_file(project_id, short_id, number).unlink(missing_ok=True)
    (short_dir(project_id, short_id) / "final.mp4").unlink(missing_ok=True)
    write_short(project_id, short_id, variants=variants, approved=False)
    start(project_id, short_id)
    return read_short(project_id, short_id)


def update_publish(project_id: str, short_id: str, title: str, description: str, tags: list[str]) -> dict:
    return write_short(project_id, short_id, publish={"title": title.strip()[:100], "description": description[:4900], "tags": [t.strip() for t in tags if t.strip()][:30]})


def publish_choice(project_id: str, short_id: str) -> dict:
    short = read_short(project_id, short_id)
    return {**default_publish(project_id, short, ex.read_script(project_id) or {}), **(short.get("publish") or {}), "uploaded": short.get("youtube")}


def upload(project_id: str, short_id: str, privacy: str | None, publish_at: str | None) -> dict:
    from . import channels, explainer, youtube_upload
    channel = channels.channel_of(explainer.state_or_empty(project_id))  # a Short of a Bink AI video goes to the Bink AI channel
    short = read_short(project_id, short_id)
    video = short_dir(project_id, short_id) / "final.mp4"
    if short.get("status") != "completed" or not video.is_file():
        raise ValueError("The Short is not finished yet")
    if short.get("youtube", {}).get("id"):
        return short["youtube"]
    choice = publish_choice(project_id, short_id)
    if not choice["title"].strip():
        raise ValueError("Write the title first")
    result = youtube_upload.upload(get_config(), video, choice["title"], choice["description"], choice["tags"], category="Education", privacy=privacy, publish_at=publish_at, synthetic=True, language="hi", channel=channel, progress_key=f"short:{project_id}/{short_id}")
    result = {**result, "channel": channel}
    write_short(project_id, short_id, youtube=result)
    return result


def resume_due() -> list[str]:
    """Continue paused Shorts whose picture limit has come back, and Shorts that were running when the server stopped."""
    started = []
    now = datetime.now(timezone.utc)
    for project in ex.list_projects():
        for item in list_shorts(project["id"]):
            key = f"{project['id']}/{item['id']}"
            if key in _running:
                continue
            state = read_short(project["id"], item["id"])
            due = state.get("resume_after")
            if (state.get("status") == "paused" and (not due or datetime.fromisoformat(due) <= now)) or state.get("status") in ACTIVE:
                if start(project["id"], item["id"]):
                    started.append(key)
    return started
