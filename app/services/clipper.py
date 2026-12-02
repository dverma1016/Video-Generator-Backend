"""Clip Shorts: cut vertical, captioned Shorts out of a long video.

Pipeline: audio -> transcript with word times (Groq Whisper) -> the most engaging self-contained moments (a language model) ->
9:16 clips with word-by-word captions (FFmpeg) -> a title and description for each clip.
Everything is stored under CLIPS_OUTPUT_DIR, apart from the animation studio's projects."""
import json
import re
import subprocess
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from ..config import get_config
from .chat_api import GROQ_URL, chat_json
from .video_editor import WHITE, YELLOW, _ass_escape, _ass_time

WHISPER_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
CHUNK_SECONDS = 600  # audio is sent to the transcriber in ten-minute pieces
WINDOW_SECONDS = 600  # and the moment finder reads the transcript in ten-minute windows
WINDOW_STEP = 480  # that start every eight minutes, so they overlap
CLIP_FILE = re.compile(r"clip_\d{2}\.mp4")


# ---------------------------------------------------------------- storage
def clips_root() -> Path:
    root = get_config().clips_output_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def new_clip_id() -> str:
    prefix = date.today().strftime("%Y-%m-%d")
    taken = [int(path.name.rsplit("_", 1)[1]) for path in clips_root().iterdir() if path.name.startswith(prefix + "_") and path.name.rsplit("_", 1)[1].isdigit()]
    return f"{prefix}_{max(taken, default=0) + 1:03d}"


def clip_dir(clip_id: str) -> Path:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{3}", clip_id):
        raise ValueError("Invalid clip project identifier")
    return clips_root() / clip_id


_lock = threading.Lock()


def read_state(clip_id: str) -> dict:
    path = clip_dir(clip_id) / "state.json"
    if not path.is_file():
        raise FileNotFoundError(clip_id)
    return json.loads(path.read_text(encoding="utf-8"))


def write_state(clip_id: str, **changes) -> dict:
    with _lock:
        path = clip_dir(clip_id) / "state.json"
        state = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        state.update(changes)
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        return state


def list_projects() -> list[dict]:
    projects = []
    for path in sorted(clips_root().iterdir(), reverse=True):
        if (path / "state.json").is_file():
            state = json.loads((path / "state.json").read_text(encoding="utf-8"))
            projects.append({k: state.get(k) for k in ("id", "title", "status", "stage", "progress", "message", "source_kind", "created_at")} | {"clip_count": len(state.get("clips", []))})
    return projects


# ---------------------------------------------------------------- FFmpeg helpers
def _run(command: list[str], label: str, timeout: int = 3600) -> subprocess.CompletedProcess:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{label} failed: {(result.stderr or result.stdout)[-1500:]}")
    return result


def probe(ffprobe: str, source: Path) -> dict:
    result = _run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration", "-of", "json", str(source)], "Reading the video")
    data = json.loads(result.stdout)
    stream = (data.get("streams") or [{}])[0]
    return {"duration": float(data.get("format", {}).get("duration", 0)), "width": int(stream.get("width", 0)), "height": int(stream.get("height", 0))}


# ---------------------------------------------------------------- transcript
def transcribe(key: str, model: str, language: str, audio: Path, offset: float) -> list[dict]:
    """Words with times (seconds on the source video's clock) for one audio piece."""
    last = ""
    for attempt in range(3):
        try:
            response = httpx.post(
                WHISPER_URL, headers={"Authorization": f"Bearer {key}"}, timeout=300,
                data={"model": model, "response_format": "verbose_json", "timestamp_granularities[]": "word", "language": language, "temperature": "0"},
                files={"file": (audio.name, audio.read_bytes(), "audio/mpeg")},
            )
        except httpx.HTTPError as exc:
            last = str(exc)
            continue
        if response.status_code == 429 or response.status_code >= 500:
            last = f"{response.status_code}: {response.text[:200]}"
            import time
            time.sleep(8 * (attempt + 1))
            continue
        if response.status_code >= 400:
            raise RuntimeError(f"Transcription failed ({response.status_code}): {response.text[:300]}")
        return [{"w": item["word"].strip(), "s": round(item["start"] + offset, 2), "e": round(item["end"] + offset, 2)} for item in response.json().get("words", []) if item.get("word", "").strip()]
    raise RuntimeError(f"Transcription failed after retries: {last}")


def transcript_lines(words: list[dict], max_words: int = 16, gap: float = 0.7) -> list[dict]:
    """Words grouped into sentence-sized lines (a pause, sentence-ending punctuation or length starts a new line)."""
    lines: list[dict] = []
    current: list[dict] = []
    for word in words:
        if current and (word["s"] - current[-1]["e"] > gap or len(current) >= max_words):
            lines.append({"s": current[0]["s"], "e": current[-1]["e"], "text": " ".join(w["w"] for w in current)})
            current = []
        current.append(word)
        if re.search(r"[.!?]$", word["w"]) and len(current) >= 4:
            lines.append({"s": current[0]["s"], "e": current[-1]["e"], "text": " ".join(w["w"] for w in current)})
            current = []
    if current:
        lines.append({"s": current[0]["s"], "e": current[-1]["e"], "text": " ".join(w["w"] for w in current)})
    return lines


# ---------------------------------------------------------------- moments
LANGUAGE_RULE = {"en": "Write `title`, `hook` and `why` in English.", "hi": "The transcript is Hindi. Write `title` and `hook` in Hinglish (Hindi in Roman letters, the way Indians type on YouTube, for example 'Dimaag ka ye raaz'), and `why` in English."}
CONTEXT_PROMPT = """You get the timestamped transcript of a whole video (sampled when it is long). Work out what the video is really about, so that a clip cut from the middle can still tell its viewers what they are watching.

Reply with one JSON object only: {"topic": "what the video is, specific, at most 60 characters, for example 'Paneer butter masala recipe'", "kind": "recipe, tutorial, gameplay, interview, review, vlog or other", "summary": "two sentences: what happens from start to end", "outline": [{"start": 0, "section": "the part of the video that begins at this second, for example 'Making the gravy'"}]}

The outline has 3-12 entries in time order. Use the real names the speaker uses (the dish, the game, the product, the person)."""
MOMENT_PROMPT = """You are a Shorts editor. You get a timestamped transcript of part of a long video. Pick the most engaging self-contained moments that work as a vertical Short of {low}-{high} seconds.

{context_block}A good moment: opens with a hook in its first seconds (a surprising claim, a question, a conflict, a joke), makes sense without the rest of the video, builds, and ends on a payoff or a clean sentence. Avoid intros, sponsor reads, housekeeping and moments that depend on something shown earlier.

Prefer a whole section of the outline, or one complete part of it (it starts where the speaker begins that topic or step and ends where the speaker is done with it), over a random stretch of the video. Never start or end in the middle of a sentence or an action.

The viewer sees only this clip, so it must say what it is about: if the clip is a step of a process (a recipe, a tutorial, a build), start where that step is introduced or where the thing being made is named, never in the middle of an unexplained action; name the subject in `title` and in `label`.

Rules:
- `start` is the start time of a transcript line and `end` is the end time of a later line, in seconds, so the clip starts and ends on a whole sentence.
- `end` minus `start` is between {low} and {high} seconds.
- Return at most {count} moments, no overlap, best first.
- `title`: a curiosity title of at most 60 characters that names the subject. `hook`: the first line viewers hear or a one-line teaser. `label`: what is being made or discussed, shown on the clip the whole time, at most 45 characters, for example 'Paneer Butter Masala: the gravy'. `score`: 1-10 for how likely it is to hold viewers. `why`: a few words.

{language_rule}

Reply with one JSON object only: {{"clips": [{{"start": 0, "end": 0, "title": "", "hook": "", "label": "", "score": 0, "why": ""}}]}}"""


def analyze_video(key: str, model: str, lines: list[dict]) -> dict:
    """Read the whole video's transcript once: what it is about and its outline. Used so that every clip knows its subject. Returns {} when the answer is unusable."""
    if not lines:
        return {}
    budget = 12000  # characters: small enough for Groq's free per-minute limit
    step = 1
    while sum(len(line["text"]) + 12 for line in lines[::step]) > budget:
        step += 1
    text = "\n".join(f"[{line['s']:.0f}] {line['text']}" for line in lines[::step])
    try:
        data = json.loads(chat_json(GROQ_URL, key, model, CONTEXT_PROMPT, text, "Groq"))
    except ValueError:
        return {}
    if not isinstance(data, dict) or not str(data.get("topic", "")).strip():
        return {}
    outline = []
    for item in data.get("outline", []) if isinstance(data.get("outline"), list) else []:
        try:
            outline.append({"start": float(item["start"]), "section": str(item["section"]).strip()[:60]})
        except (KeyError, TypeError, ValueError):
            continue
    return {"topic": str(data["topic"]).strip()[:80], "kind": str(data.get("kind", "other")).strip()[:20], "summary": str(data.get("summary", "")).strip()[:400], "outline": sorted(outline, key=lambda part: part["start"])}


def context_text(context: dict) -> str:
    """The video's subject and outline as a block for the moment finder (empty when it is unknown)."""
    if not context.get("topic"):
        return ""
    parts = "\n".join(f"- from {part['start']:.0f}s: {part['section']}" for part in context.get("outline", []))
    return f"The whole video is: {context['topic']} ({context.get('kind', 'other')}). {context.get('summary', '')}\nIts outline:\n{parts}\n\n"


def find_moments(key: str, model: str, lines: list[dict], low: int, high: int, per_window: int = 4, language: str = "en", context: dict | None = None) -> list[dict]:
    """Ask for the best moments in every ten-minute window of the transcript (the windows overlap, so a moment on a border is not lost); they are only candidates, ranked later."""
    if not lines:
        return []
    found: list[dict] = []
    end = lines[-1]["e"]
    window_start = lines[0]["s"]
    while window_start < end:
        window = [line for line in lines if window_start <= line["s"] < window_start + WINDOW_SECONDS]
        last = window_start + WINDOW_SECONDS >= end
        window_start += WINDOW_STEP
        if len(window) >= 4:
            text = "\n".join(f"[{line['s']:.1f}-{line['e']:.1f}] {line['text']}" for line in window)
            answer = chat_json(GROQ_URL, key, model, MOMENT_PROMPT.format(low=low, high=high, count=per_window, context_block=context_text(context or {}), language_rule=LANGUAGE_RULE.get(language, LANGUAGE_RULE["en"])), text, "Groq")
            try:
                data = json.loads(answer)
            except ValueError:
                data = {}
            for item in data.get("clips", []) if isinstance(data, dict) else []:
                try:
                    found.append({"start": float(item["start"]), "end": float(item["end"]), "title": str(item.get("title", "")).strip()[:90],
                                  "hook": str(item.get("hook", "")).strip(), "label": str(item.get("label", "")).strip()[:60], "score": float(item.get("score", 5)), "why": str(item.get("why", "")).strip()})
                except (KeyError, TypeError, ValueError):
                    continue
        if last:
            break
    return found


PAUSE = 0.45  # a silence this long between two words is where a sentence ends
TERMINAL = re.compile(r"[.!?\u0964]$")


def _sentence_start(words: list[dict], index: int) -> bool:
    return index <= 0 or bool(TERMINAL.search(words[index - 1]["w"])) or words[index]["s"] - words[index - 1]["e"] >= PAUSE


def _sentence_end(words: list[dict], index: int) -> bool:
    return index >= len(words) - 1 or bool(TERMINAL.search(words[index]["w"])) or words[index + 1]["s"] - words[index]["e"] >= PAUSE


def snap_to_sentences(words: list[dict], first: int, last: int, reach: float = 8.0) -> tuple[int, int]:
    """Move a clip's first and last word to the nearest sentence start / end (the start backwards first, the end forwards first), so it never opens or closes in the middle of a sentence. Kept as it is when no boundary is within `reach` seconds."""
    begin = None
    for i in range(first, -1, -1):
        if words[first]["s"] - words[i]["s"] > reach:
            break
        if _sentence_start(words, i):
            begin = i
            break
    if begin is None:
        for i in range(first, len(words)):
            if words[i]["s"] - words[first]["s"] > reach:
                break
            if _sentence_start(words, i):
                begin = i
                break
    finish = None
    for i in range(last, len(words)):
        if words[i]["e"] - words[last]["e"] > reach:
            break
        if _sentence_end(words, i):
            finish = i
            break
    if finish is None:
        for i in range(last, -1, -1):
            if words[last]["e"] - words[i]["e"] > reach:
                break
            if _sentence_end(words, i):
                finish = i
                break
    begin, finish = first if begin is None else begin, last if finish is None else finish
    return (begin, finish) if finish > begin else (first, last)


def choose_clips(found: list[dict], words: list[dict], low: int, high: int, count: int, duration: float) -> list[dict]:
    """Snap each moment to whole sentences, drop the ones that are too short, too long, nearly silent or overlap a better one, keep the best `count` in video order."""
    if not words:
        return []
    chosen: list[dict] = []
    for moment in sorted(found, key=lambda item: item["score"], reverse=True):
        indexes = [i for i, w in enumerate(words) if moment["start"] - 0.3 <= w["s"] and w["e"] <= moment["end"] + 0.3]
        if not indexes:
            continue
        first, last = snap_to_sentences(words, indexes[0], indexes[-1])
        for a, b in ((first, last), (indexes[0], indexes[-1])):  # the sentence-aligned cut; the model's own cut when that one is too long
            start, end = max(0.0, words[a]["s"] - 0.15), min(duration, words[b]["e"] + 0.35)
            if end - start <= high + 6:
                break
        if end - start < low * 0.8 or end - start > high + 6:
            continue
        if (b - a + 1) / max(end - start, 1.0) < 0.6:  # almost no speech: nothing to caption, nothing to follow
            continue
        if any(start < other["end"] and end > other["start"] for other in chosen):
            continue
        chosen.append({**moment, "start": round(start, 2), "end": round(end, 2)})
        if len(chosen) == count:
            break
    return sorted(chosen, key=lambda item: item["start"])


RANK_PROMPT = """You are the final editor of a Shorts channel. You get {n} candidate clips cut from ONE long video. For each you see its time, a working title, the words said just BEFORE it, and its transcript (CLIP).

{context_block}Judge every clip as a viewer who has NOT seen the rest of the video and sees only this clip:
- complete: it starts where a thought, step or topic really begins (not in the middle of one) and ends where it is finished (not cut off);
- clear: the viewer understands what is going on and what it is about (the subject is named or obvious from the words);
- worth it: it has a hook at the start and a payoff, a result or a clean ending.

Score 1-10, strictly: 6 = acceptable, 8 = excellent. Give 0 to a clip that opens or closes in the middle of a thought, needs something said earlier to be understood, is an intro, outro, sponsor read or housekeeping, or is mostly filler. Judge by the words only; do not invent what is not in them.
`why` is a few words in English.

Reply with one JSON object only: {{"ranking": [{{"id": 1, "score": 0, "why": ""}}]}} with one entry for every id."""
MIN_GOOD = 6


def rank_moments(key: str, model: str, pool: list[dict], words: list[dict], count: int, context: dict | None = None, language: str = "en") -> list[dict]:
    """The final choice: one model call reads every candidate side by side (so the scores are comparable across the whole video), weak ones are dropped, the best `count` are kept in video order. A bad answer falls back to the first scores."""
    def best(items: list[dict]) -> list[dict]:
        return sorted(sorted(items, key=lambda item: item["score"], reverse=True)[:count], key=lambda item: item["start"])

    if len(pool) <= 1:
        return list(pool)
    shown = sorted(pool, key=lambda item: item["score"], reverse=True)[:14]
    text = "\n\n".join(
        f"#{number} [{item['start']:.0f}s-{item['end']:.0f}s, {item['end'] - item['start']:.0f} s] {item['title']}\nBEFORE: {snippet(words, item['start'] - 8, item['start'] - 0.05, 200) or '(the video starts here)'}\nCLIP: {snippet(words, item['start'], item['end'], 520)}"
        for number, item in enumerate(shown, 1))
    try:
        data = json.loads(chat_json(GROQ_URL, key, model, RANK_PROMPT.format(n=len(shown), context_block=context_text(context or {})), text, "Groq"))
        rows = {int(row["id"]): row for row in data.get("ranking", []) if isinstance(row, dict) and "id" in row}
    except (ValueError, TypeError, AttributeError):
        return best(shown)
    if not rows:
        return best(shown)
    scored = []
    for number, item in enumerate(shown, 1):
        row = rows.get(number, {})
        try:
            score = float(row.get("score", 4))
        except (TypeError, ValueError):
            score = 4.0
        scored.append({**item, "score": score, "why": str(row.get("why") or item.get("why", "")).strip()})
    good = [item for item in scored if item["score"] >= MIN_GOOD]
    return best(good or sorted(scored, key=lambda item: item["score"], reverse=True)[:1])


# ---------------------------------------------------------------- captions and clips
def write_captions(words: list[dict], start: float, end: float, destination: Path, width: int, height: int, per_caption: int = 3, font: str = "Arial", margin_bottom: int | None = None, label: str = "") -> None:
    """Word-by-word highlighted captions for one clip; times are relative to the clip's start. A label (what the video is about, e.g. the dish being made) sits in a box at the top the whole clip."""
    size = 52 if width <= 720 else 78
    outline = 4 if width <= 720 else 6
    margin_x = round(width * 0.12)
    margin_bottom = round(height * 0.16) if margin_bottom is None else margin_bottom
    inside = [w for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.1]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Caption,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},2,2,{margin_x},{margin_x},{margin_bottom},1",
        f"Style: Label,{font},{round(size * 0.62)},&H00FFFFFF,&H000000FF,&H00000000,&HB0000000,-1,0,0,0,100,100,0,0,3,10,0,8,{round(width * 0.08)},{round(width * 0.08)},{round(height * 0.06)},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if label.strip():
        lines.append(f"Dialogue: 1,{_ass_time(0)},{_ass_time(max(1.0, end - start))},Label,,0,0,0,,{_ass_escape(label.strip()[:60])}")
    groups: list[list[dict]] = []
    for word in inside:
        if not groups or len(groups[-1]) >= per_caption or word["s"] - groups[-1][-1]["e"] > 0.5:
            groups.append([])
        groups[-1].append(word)
    for group_index, group in enumerate(groups):
        following = groups[group_index + 1][0]["s"] if group_index + 1 < len(groups) else None
        for position, word in enumerate(group):
            begin = word["s"] - start
            finish = group[position + 1]["s"] - start if position + 1 < len(group) else min(word["e"] + 0.15, (following if following is not None else 1e9)) - start
            if finish <= begin:
                continue
            text = " ".join(f"{YELLOW}{_ass_escape(item['w'])}{WHITE}" if index == position else _ass_escape(item["w"]) for index, item in enumerate(group))
            lines.append(f"Dialogue: 0,{_ass_time(begin)},{_ass_time(finish)},Caption,,0,0,0,,{text}")
    destination.write_text("\n".join(lines), encoding="utf-8-sig")


def render_clip(ffmpeg: str, source: Path, info: dict, clip: dict, words: list[dict], destination: Path, resolution: str, background: str, fonts_dir: Path, language: str = "en") -> None:
    width, height = (int(value) for value in resolution.split("x"))
    captions = destination.with_suffix(".ass")
    wide = background != "crop" and info["width"] > info["height"]
    free = height - (height + width * info["height"] / info["width"]) / 2 if wide else 0  # the blurred band below the picture
    # a wide video sits in the middle: the captions go in the middle of the band under it, never on the picture; a vertical video has no such band (they sit low on it)
    write_captions(words, clip["start"], clip["end"], captions, width, height, font="Nirmala UI" if language == "hi" else "Arial", margin_bottom=round(free * 0.5) if wide else None, label=clip.get("label", ""))
    escaped = captions.as_posix().replace(":", r"\:").replace("'", r"\'")
    fonts = fonts_dir.as_posix().replace(":", r"\:").replace("'", r"\'")
    if background == "crop" or info["width"] <= info["height"]:  # a vertical source just fills the frame
        graph = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},ass='{escaped}':fontsdir='{fonts}'"
    else:  # a wide source sits in the middle over a blurred, enlarged copy of itself
        graph = (
            f"split[a][b];[a]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},boxblur=24:3[bg];"
            f"[b]scale={width}:-2:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,ass='{escaped}':fontsdir='{fonts}'"
        )
    _run([
        ffmpeg, "-y", "-ss", f"{clip['start']:.2f}", "-t", f"{clip['end'] - clip['start']:.2f}", "-i", str(source), "-vf", graph,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", "30", "-pix_fmt", "yuv420p", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(destination),
    ], f"Rendering {destination.name}")


def description_for(clip: dict, state: dict) -> str:
    lines = [clip["hook"] or clip["title"], ""]
    topic = ((state.get("context") or {}).get("topic") or "").strip()
    if topic:
        lines += [f"From a video about: {topic}", ""]
    lines += ["#Shorts"]
    return "\n".join(lines)


# ---------------------------------------------------------------- sources: this studio, a file, a YouTube link
def studio_videos() -> list[dict]:
    """Finished videos of this studio (long and Short) that can be cut into Shorts."""
    config = get_config()
    found: list[dict] = []
    for kind, root in (("long", Path(config.explainer_output_dir)), ("short", Path(config.output_root))):
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir(), reverse=True):
            video = folder / "final.mp4"
            if not video.is_file():
                continue
            title = folder.name
            for name in ("state.json", "story.json", "script.json"):
                path = folder / name
                if path.is_file():
                    try:
                        data = json.loads(path.read_text(encoding="utf-8"))
                        title = str(data.get("title") or data.get("topic") or title)[:100]
                        break
                    except (ValueError, OSError):
                        continue
            found.append({"kind": kind, "id": folder.name, "title": title, "megabytes": round(video.stat().st_size / 1e6)})
    return found


def studio_path(kind: str, folder_id: str) -> Path:
    config = get_config()
    root = Path(config.explainer_output_dir if kind == "long" else config.output_root)
    if kind not in ("long", "short") or not re.fullmatch(r"[\w.-]+", folder_id):
        raise ValueError("That studio video does not exist")
    path = root / folder_id / "final.mp4"
    if not path.is_file():
        raise ValueError("That studio video is not finished yet (there is no final.mp4)")
    return path


def language_for(kind: str, chosen: str) -> str:
    """Whisper language code: what the user chose, otherwise the language of the studio's own videos or the CLIPS_LANGUAGE setting."""
    config = get_config()
    if chosen in ("hi", "en"):
        return chosen
    if kind == "long":
        return config.explainer_language if config.explainer_language in ("hi", "en") else "hi"
    if kind == "short":
        return "hi" if str(config.short_language).lower().startswith("hi") else "en"
    return config.clips_language


def upload_dir() -> Path:
    folder = clips_root() / "_uploads"
    folder.mkdir(exist_ok=True)
    return folder


def download_youtube(url: str, root: Path, ffmpeg: str) -> dict:
    """Download a YouTube video (up to 1080p) with yt-dlp (free). Returns title/channel/url for the credit line. Raises RuntimeError with what to do when YouTube refuses."""
    import sys
    base = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings"]
    if ffmpeg and Path(ffmpeg).parent.name:
        base += ["--ffmpeg-location", str(Path(ffmpeg).parent)]
    try:
        meta = _run([*base, "--dump-single-json", "--skip-download", url], "Reading the YouTube link", timeout=180)
    except (RuntimeError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"YouTube did not give this video ({str(exc)[-220:]}). Check the link, or download the video yourself and use 'From my computer'.") from exc
    data = json.loads(meta.stdout)
    if (data.get("duration") or 0) > 3 * 3600:
        raise RuntimeError("The video is longer than 3 hours. Cut a shorter part of it first.")
    if data.get("is_live"):
        raise RuntimeError("This is a live stream. Wait until it has ended.")
    target = root / "source.mp4"
    if not target.is_file():
        try:
            _run([*base, "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4", "-o", str(root / "source.%(ext)s"), url], "Downloading the video", timeout=3600)
        except (RuntimeError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"The download from YouTube failed ({str(exc)[-220:]}). Try again in a few minutes, or download the video yourself and use 'From my computer'.") from exc
    if not target.is_file():
        raise RuntimeError("The download finished but no video file was made. Download the video yourself and use 'From my computer'.")
    return {"title": data.get("title", ""), "channel": data.get("channel") or data.get("uploader") or "", "url": data.get("webpage_url") or url, "license": data.get("license") or ""}


# ---------------------------------------------------------------- pause, approval, running
class Paused(Exception):
    """The job stops here and continues later: `resume_after` is when it may continue by itself (None: only when the user presses Continue)."""

    def __init__(self, message: str, resume_after: str | None = None) -> None:
        super().__init__(message)
        self.resume_after = resume_after


class Cancelled(Exception):
    """The user cancelled the project; the job stops at the next safe point."""


def _checkpoint(clip_id: str) -> None:
    state = read_state(clip_id)
    if state.get("cancel_requested"):
        raise Cancelled("Cancelled")
    if state.get("pause_requested"):
        raise Paused("Paused. Press Continue to go on from here; nothing is lost.")


def _quota_pause(exc: Exception) -> Paused | None:
    text = str(exc).lower()
    if "429" in text or "daily limit" in text or "rate limit" in text:
        after = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
        return Paused("Groq's free limit is used up for now. It continues by itself in about 30 minutes (everything done so far is saved).", after)
    return None


_running: set[str] = set()
_state_lock = threading.Lock()
_one_at_a_time = threading.Semaphore(1)  # transcribing and rendering are heavy; jobs wait their turn
ACTIVE = ("queued", "running")


def start(clip_id: str) -> bool:
    """Run the project in the background unless it is already running."""
    with _state_lock:
        if clip_id in _running:
            return False
        _running.add(clip_id)
    write_state(clip_id, status="queued", message="Waiting to start", error=None)

    def job() -> None:
        try:
            with _one_at_a_time:
                run(clip_id)
        finally:
            with _state_lock:
                _running.discard(clip_id)

    threading.Thread(target=job, name=f"clips-{clip_id}", daemon=True).start()
    return True


def request_pause(clip_id: str) -> dict:
    """Stop at the next safe point (between audio pieces / between Shorts). A project that waits already stops."""
    state = read_state(clip_id)
    if state["status"] in ACTIVE:
        return write_state(clip_id, pause_requested=True, message="Pausing at the next safe point…")
    return state


def cancel(clip_id: str) -> dict:
    """Stop a project at the next safe point (between audio pieces / between Shorts; a Short that is being cut is finished first). Another one is marked cancelled at once. Nothing made so far is deleted."""
    state = read_state(clip_id)
    if state["status"] in ACTIVE:
        return write_state(clip_id, cancel_requested=True, message="Cancelling… it stops as soon as the part that is being made is finished.")
    if state["status"] in ("completed", "cancelled"):
        return state
    return write_state(clip_id, status="cancelled", gate=None, pause_requested=False, manual_pause=True, message="Cancelled. Continue goes on from where it stopped, or delete the project.")


def delete(clip_id: str) -> None:
    """Remove a project with its Shorts and thumbnails, and the video file that was uploaded for it (never a file the user pointed to). A working project must be cancelled first."""
    import shutil
    state = read_state(clip_id)
    with _state_lock:
        working = clip_id in _running
    if working or state.get("status") in ACTIVE:
        raise ValueError("The project is working right now. Cancel it first, then delete it.")
    source = Path(state.get("source_path") or "")
    shutil.rmtree(clip_dir(clip_id))
    try:
        if state.get("source_type") == "path" and source.parent == upload_dir() and not any(p.get("source_path") == str(source) for p in (read_state(item["id"]) for item in list_projects())):
            source.unlink(missing_ok=True)  # the copy this tool received from the browser, when no other project uses it
    except OSError:
        pass


def resume(clip_id: str) -> dict:
    write_state(clip_id, pause_requested=False, cancel_requested=False, manual_pause=False, resume_after=None)
    start(clip_id)
    return read_state(clip_id)


def approve(clip_id: str) -> dict:
    state = read_state(clip_id)
    if state.get("status") != "awaiting_approval":
        raise ValueError("The project is not waiting for an approval")
    write_state(clip_id, **({"moments_approved": True} if state.get("gate") == "moments" else {"clips_approved": True}), gate=None)
    start(clip_id)
    return read_state(clip_id)


def words_of(clip_id: str) -> list[dict]:
    path = clip_dir(clip_id) / "transcript.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def snippet(words: list[dict], start: float, end: float, limit: int = 260) -> str:
    text = " ".join(w["w"] for w in words if start - 0.05 <= w["s"] and w["e"] <= end + 0.1)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def update_moments(clip_id: str, moments: list[dict]) -> dict:
    """The user's edits of the proposed Shorts: times, title, which ones to make, and moments of their own. Only while the project waits or is paused."""
    state = read_state(clip_id)
    if state["status"] in ACTIVE:
        raise ValueError("The project is working right now; pause it or wait until it stops")
    duration = float((state.get("info") or {}).get("duration") or 0)
    words = words_of(clip_id)
    existing = {m["id"]: m for m in state.get("moments", [])}
    next_id = max(existing, default=0) + 1
    cleaned: list[dict] = []
    for item in moments:
        start, end = round(max(0.0, float(item["start"])), 2), round(min(duration or 1e9, float(item["end"])), 2)
        if end - start < 8:
            raise ValueError(f"A Short needs at least 8 seconds ({item.get('title') or 'a moment'}: {end - start:.0f} s).")
        if end - start > 180:
            raise ValueError(f"A Short can be at most 3 minutes long ({item.get('title') or 'a moment'}: {end - start:.0f} s).")
        moment_id = int(item.get("id") or 0)
        if moment_id not in existing:
            moment_id, next_id = next_id, next_id + 1
        if moment_id > 99:
            raise ValueError("Too many Shorts in one project (the most is 99).")
        old = existing.get(moment_id, {})
        cleaned.append({"id": moment_id, "start": start, "end": end, "title": str(item.get("title") or old.get("title") or "My Short").strip()[:90], "hook": str(item.get("hook") or old.get("hook") or "").strip(),
                        "label": str(item["label"] if item.get("label") is not None else old.get("label", "")).strip()[:60],
                        "score": old.get("score", 5), "why": old.get("why", "chosen by you" if moment_id not in existing else ""), "keep": bool(item.get("keep", True)), "text": snippet(words, start, end)})
    if not any(m["keep"] for m in cleaned):
        raise ValueError("Keep at least one Short.")
    cleaned.sort(key=lambda m: m["start"])
    return write_state(clip_id, moments=cleaned)


def redo_clip(clip_id: str, moment_id: int, new_start: float | None = None, new_end: float | None = None) -> dict:
    """Cut one Short again (optionally with new start and end times). The others are kept."""
    state = read_state(clip_id)
    if state["status"] in ACTIVE:
        raise ValueError("The project is working right now; pause it or wait until it stops")
    moments = state.get("moments", [])
    if not any(m["id"] == moment_id for m in moments):
        raise IndexError(moment_id)
    if new_start is not None and new_end is not None:
        update_moments(clip_id, [{**m, **({"start": new_start, "end": new_end} if m["id"] == moment_id else {})} for m in moments])
    (clip_dir(clip_id) / f"clip_{moment_id:02d}.mp4").unlink(missing_ok=True)
    write_state(clip_id, clips_approved=False, gate=None, uploads={k: v for k, v in state.get("uploads", {}).items() if k != str(moment_id)})
    start(clip_id)
    return read_state(clip_id)


def default_publish(clip: dict, state: dict) -> dict:
    """What goes to YouTube for one Short unless the user changes it: the title, the description, simple tags."""
    words = [w for w in re.sub(r"[^\w\s]", " ", clip["title"].lower()).split() if len(w) > 3][:6]
    title = clip["title"].strip()
    title = title if "#shorts" in title.lower() else f"{title[:90]} #Shorts"
    return {"title": title[:100], "description": clip.get("description", ""), "tags": ["shorts", *words]}


def upload_short(clip_id: str, moment_id: int, title: str, description: str, tags: list[str], privacy: str | None, publish_at: str | None) -> dict:
    """Publish one finished Short to the user's own channel (only when the user presses the button). Raises ValueError / RuntimeError with what to do."""
    from . import youtube_upload
    config = get_config()
    state = read_state(clip_id)
    clip = next((c for c in state.get("clips", []) if c["id"] == moment_id), None)
    video = clip_dir(clip_id) / f"clip_{moment_id:02d}.mp4"
    if not clip or not video.is_file():
        raise ValueError("This Short is not cut yet")
    if state.get("status") in ACTIVE:
        raise ValueError("The project is working right now")
    done = state.get("uploads", {}).get(str(moment_id))
    if done:
        return done
    if not title.strip():
        raise ValueError("Write the title first")
    own_studio = state.get("source_type") == "studio"
    result = youtube_upload.upload(config, video, title, description, tags, category="Education", privacy=privacy, publish_at=publish_at, synthetic=own_studio, language=state.get("language") or "hi", progress_key=f"clip:{clip_id}/{moment_id}")
    uploads = {**state.get("uploads", {}), str(moment_id): result}
    write_state(clip_id, uploads=uploads)
    return result


# ---------------------------------------------------------------- thumbnails (9:16, three to choose from)
THUMB_FILE = re.compile(r"thumb_\d{2}_[123]\.jpg")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def thumb_name(moment_id: int, number: int) -> str:
    return f"thumb_{moment_id:02d}_{number}.jpg"


def thumbnail_text(title: str) -> str:
    """The big words on a thumbnail: the Short's title without hashtags, at most 5 words (the page lets the user change them)."""
    words = [w for w in re.sub(r"#\w+", " ", title).replace("!", "").replace("?", " ?").split() if w]
    return " ".join(words[:5]).upper() if not DEVANAGARI.search(title) else " ".join(words[:5])


def thumbnail_lines(text: str) -> list[str]:
    """Two or three short lines (a thumbnail is read in a glance)."""
    words = text.split()
    if len(words) <= 2:
        return [" ".join(words)]
    parts = 2 if len(words) <= 4 else 3
    size = -(-len(words) // parts)
    return [" ".join(words[i:i + size]) for i in range(0, len(words), size)]


def thumbnail_ass(text: str, width: int, height: int, top_band: float, variant: int) -> str:
    """Big outlined words in the band above the picture (the whole top part when there is no band). The last line has the accent colour."""
    lines = thumbnail_lines(text)
    longest = max((len(line) for line in lines), default=1)
    devanagari = bool(DEVANAGARI.search(text))
    size = int(min(width * 0.17, (width * 0.86) / max(longest * (0.45 if devanagari else 0.47), 1)))
    font = "Poppins Black" if devanagari else "Anton"  # free display fonts in assets/fonts (SIL Open Font Licence)
    accents = ("&H0000E5FF&", "&H0000A5FF&", "&H0036F57F&")  # yellow, orange, green (BGR)
    accent = accents[variant % 3]
    block = len(lines) * size * 1.12
    margin = round(max(40, (top_band - block) / 2)) if top_band > 0 else round(height * 0.08)
    body = r"\N".join(line if index < len(lines) - 1 or len(lines) == 1 else r"{\c" + accent + "}" + line for index, line in enumerate(lines))
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: T,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,{max(6, size // 9)},3,8,{round(width * 0.05)},{round(width * 0.05)},{margin},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,0:00:00.00,0:00:05.00,T,,0,0,0,,{body}",
    ])


def thumbnail_times(ffmpeg: str, source: Path, start: float, end: float, count: int = 3) -> list[float]:
    """Three good moments of a Short to use as thumbnail pictures: sharp, not dark, not washed out, and well apart from each other."""
    import numpy as np
    length = end - start
    scored: list[tuple[float, float]] = []
    for step in range(1, 13):
        moment = round(start + length * step / 13, 2)
        result = subprocess.run([ffmpeg, "-loglevel", "error", "-ss", f"{moment:.2f}", "-i", str(source), "-frames:v", "1", "-vf", "scale=160:90,format=gray", "-f", "rawvideo", "-"], capture_output=True, timeout=60, check=False)
        if result.returncode != 0 or len(result.stdout) < 160 * 90:
            continue
        pixels = np.frombuffer(result.stdout[:160 * 90], dtype=np.uint8).reshape(90, 160).astype(float)
        if not 35 < pixels.mean() < 225 or pixels.std() < 18:
            continue
        scored.append((float(np.abs(np.diff(pixels, axis=1)).mean() + np.abs(np.diff(pixels, axis=0)).mean()), moment))
    chosen: list[float] = []
    for _, moment in sorted(scored, reverse=True):
        if all(abs(moment - other) >= length * 0.2 for other in chosen):
            chosen.append(moment)
        if len(chosen) == count:
            break
    for step in (0.25, 0.5, 0.75):  # a video with few usable frames: evenly spaced ones fill up
        if len(chosen) >= count:
            break
        moment = round(start + length * step, 2)
        if moment not in chosen:
            chosen.append(moment)
    return sorted(chosen)[:count]


def make_thumbnails(clip_id: str, moment_id: int, text: str | None = None, shift: int = 0) -> dict:
    """Three 9:16 thumbnails for one Short (pictures from the video itself with the title in big letters). `shift` > 0 picks other pictures than before."""
    config = get_config()
    state = read_state(clip_id)
    clip = next((c for c in state.get("clips", []) if c["id"] == moment_id), None)
    if not clip:
        raise ValueError("This Short is not cut yet")
    source = Path(state["source_path"])
    if not source.is_file():
        raise ValueError("The source video is not there any more")
    info = state.get("info") or probe(config.ffprobe_executable, source)
    width, height = (int(v) for v in config.clips_resolution.split("x"))
    wide = (state.get("framing") or config.clips_background) != "crop" and info["width"] > info["height"]
    band = (height - width * info["height"] / info["width"]) / 2 if wide else 0
    root = clip_dir(clip_id)
    text = " ".join((text or thumbnail_text(clip["title"])).split())[:60]
    if not text:
        raise ValueError("Write the words for the thumbnail")
    inner = max(8.0, (clip["end"] - clip["start"]))
    times = thumbnail_times(config.ffmpeg_executable, source, clip["start"] + 0.5 + (shift % 3) * inner * 0.04, clip["end"] - 0.5)
    fonts = (Path(config.thumbnail_fonts_dir) if Path(config.thumbnail_fonts_dir).is_dir() else Path(config.fonts_dir)).as_posix().replace(":", r"\:").replace("'", r"\'")
    for number, moment in enumerate(times, 1):
        ass = root / f"_thumb_{number}.ass"
        ass.write_text(thumbnail_ass(text, width, height, band, number - 1 + shift), encoding="utf-8-sig")
        escaped = ass.as_posix().replace(":", r"\:").replace("'", r"\'")
        if wide:
            graph = (f"split[a][b];[a]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},boxblur=24:3[bg];"
                     f"[b]scale={width}:-2:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,ass='{escaped}':fontsdir='{fonts}'")
        else:
            graph = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},ass='{escaped}':fontsdir='{fonts}'"
        target = root / thumb_name(moment_id, number)
        try:
            for quality in (2, 5, 9, 14):  # YouTube accepts up to 2 MB
                _run([config.ffmpeg_executable, "-y", "-ss", f"{moment:.2f}", "-i", str(source), "-frames:v", "1", "-vf", graph, "-q:v", str(quality), str(target)], f"Making thumbnail {number}", timeout=120)
                if target.stat().st_size < 1_900_000:
                    break
        finally:
            ass.unlink(missing_ok=True)
    old = state.get("thumbs", {}).get(str(moment_id), {})
    entry = {"text": text, "choice": min(old.get("choice", 1), len(times)), "count": len(times), "version": int(old.get("version", 0)) + 1}
    write_state(clip_id, thumbs={**state.get("thumbs", {}), str(moment_id): entry})
    return entry


def choose_thumbnail(clip_id: str, moment_id: int, number: int) -> dict:
    state = read_state(clip_id)
    entry = state.get("thumbs", {}).get(str(moment_id))
    if not entry or not 1 <= number <= entry["count"]:
        raise ValueError("Make the thumbnails first")
    entry = {**entry, "choice": number}
    write_state(clip_id, thumbs={**state["thumbs"], str(moment_id): entry})
    return entry


def preview(clip_id: str, start: float, end: float) -> Path:
    """A small 480p preview of a part of the source video, so the user can check where a Short starts and ends."""
    config = get_config()
    state = read_state(clip_id)
    source = Path(state["source_path"])
    if not source.is_file():
        raise FileNotFoundError("The source video is not there any more")
    length = max(2.0, min(float(end) - float(start), 70.0))
    target = clip_dir(clip_id) / "_preview.mp4"
    _run([config.ffmpeg_executable, "-y", "-ss", f"{max(0.0, float(start)):.2f}", "-t", f"{length:.2f}", "-i", str(source), "-vf", "scale=-2:360,format=yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
          "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(target)], "Making the preview", timeout=300)
    return target


# ---------------------------------------------------------------- the whole job
def run(clip_id: str) -> None:
    config = get_config()
    root = clip_dir(clip_id)
    try:
        state = read_state(clip_id)
        if not config.groq_api_key:
            raise RuntimeError("GROQ_API_KEY is empty in .env (it is used for the transcript and for picking the moments)")
        write_state(clip_id, status="running", stage="source", message="Getting the video ready", error=None)
        if state.get("source_type") == "youtube":
            write_state(clip_id, stage="download", progress=2, message="Downloading the video from YouTube (a few minutes)")
            _checkpoint(clip_id)
            meta = download_youtube(state["source_url"], root, config.ffmpeg_executable)
            credit = state.get("credit") or f"{meta['title']} by {meta['channel']}, {meta['url']}"
            write_state(clip_id, source_path=str(root / "source.mp4"), credit=credit, title=state.get("title_set") and state["title"] or (meta["title"] or state["title"])[:100], youtube_license=meta["license"])
            state = read_state(clip_id)
        source = Path(state["source_path"])
        if not source.is_file():
            raise RuntimeError(f"The video file is not there any more: {source}")
        info = state.get("info") or probe(config.ffprobe_executable, source)
        if info["duration"] < 60:
            raise RuntimeError("The video is shorter than a minute; there is nothing to cut.")
        language = state.get("language") or config.clips_language

        # 1. transcript: every ten-minute piece is saved, so a pause or a stop never repeats finished pieces
        words: list[dict] = []
        pieces = int(info["duration"] // CHUNK_SECONDS) + 1
        for index in range(pieces):
            begin = index * CHUNK_SECONDS
            if begin >= info["duration"]:
                break
            cache = root / f"words_{index:02d}.json"
            if not cache.is_file():
                _checkpoint(clip_id)
                write_state(clip_id, stage="transcript", info=info, progress=5 + round(35 * index / pieces), message=f"Listening: {begin / 60:.0f} of {info['duration'] / 60:.0f} minutes")
                audio = root / f"audio_{index:02d}.mp3"
                _run([config.ffmpeg_executable, "-y", "-ss", str(begin), "-t", str(CHUNK_SECONDS), "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(audio)], "Extracting audio")
                try:
                    piece = transcribe(config.groq_api_key, config.clips_whisper_model, language, audio, begin)
                finally:
                    audio.unlink(missing_ok=True)
                cache.write_text(json.dumps(piece, ensure_ascii=False), encoding="utf-8")
            words += json.loads(cache.read_text(encoding="utf-8"))
        (root / "transcript.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
        if len(words) < 40:
            raise RuntimeError("Almost no speech was found in this video, so there is nothing to caption or cut. Shorts are cut from videos where people talk.")

        # 2. the moments: proposed once, then checked (and edited) by the user
        state = read_state(clip_id)
        if not state.get("moments"):
            _checkpoint(clip_id)
            write_state(clip_id, stage="moments", progress=45, message="Finding the most engaging moments")
            low, high = config.clips_min_seconds, config.clips_max_seconds
            lines = transcript_lines(words)
            if not state.get("context"):  # first understand the whole video (what is being made or discussed), then pick clips that carry that subject
                write_state(clip_id, stage="moments", progress=43, message="Understanding what the video is about")
                write_state(clip_id, context=analyze_video(config.groq_api_key, config.groq_model, lines) or {"topic": ""})
                state = read_state(clip_id)
            found = find_moments(config.groq_api_key, config.groq_model, lines, low, high, language=language, context=state.get("context") or {})
            pool = choose_clips(found, words, low, high, max(state["count"] * 3, 9), info["duration"])  # sentence-aligned candidates
            _checkpoint(clip_id)
            write_state(clip_id, stage="moments", progress=48, message="Choosing the best, complete moments")
            chosen = rank_moments(config.groq_api_key, config.groq_model, pool, words, state["count"], context=state.get("context") or {}, language=language) if pool else []
            if not chosen:
                raise RuntimeError("No good self-contained moment was found. Try a longer video or a different one.")
            topic = ((state.get("context") or {}).get("topic") or "")[:60]
            write_state(clip_id, moments=[{"id": number, **clip, "label": clip.get("label") or topic, "keep": True, "text": snippet(words, clip["start"], clip["end"])} for number, clip in enumerate(chosen, 1)])
            state = read_state(clip_id)
        if not state.get("moments_approved") and not state.get("auto_approve"):
            write_state(clip_id, status="awaiting_approval", stage="moments", gate="moments", progress=50, message="Step 1 of 2: check the moments. Change the times or titles, remove or add some, then approve.")
            return

        # 3. the Shorts: only those that are missing or were changed are cut
        kept = [m for m in state["moments"] if m.get("keep", True)]
        done = {c["id"]: c for c in state.get("clips", [])}
        results = []
        for number, moment in enumerate(kept, 1):
            name = f"clip_{moment['id']:02d}.mp4"
            old = done.get(moment["id"])
            if (root / name).is_file() and old and old["start"] == moment["start"] and old["end"] == moment["end"] and old["title"] == moment["title"] and old.get("label", "") == moment.get("label", ""):
                results.append(old)
                continue
            _checkpoint(clip_id)
            write_state(clip_id, stage="rendering", progress=50 + round(48 * (number - 1) / len(kept)), message=f"Cutting Short {number} of {len(kept)}", clips=results)
            render_clip(config.ffmpeg_executable, source, info, moment, words, root / name, config.clips_resolution, state.get("framing") or config.clips_background, Path(config.fonts_dir), language)
            (root / name).with_suffix(".ass").unlink(missing_ok=True)
            results.append({**moment, "file": name, "duration": round(moment["end"] - moment["start"], 1), "description": description_for(moment, state)})
        for other in root.glob("clip_*.mp4"):  # a Short that was removed in the review
            if other.name not in {r["file"] for r in results}:
                other.unlink(missing_ok=True)
        write_state(clip_id, clips=results)
        if not state.get("clips_approved") and not state.get("auto_approve"):
            write_state(clip_id, status="awaiting_approval", stage="review", gate="clips", progress=98, message="Step 2 of 2: watch the Shorts. Cut any of them again with new times, then approve.")
            return
        write_state(clip_id, status="completed", stage="completed", gate=None, progress=100, message=f"{len(results)} Shorts ready", clips=results)
    except Cancelled:
        write_state(clip_id, status="cancelled", gate=None, cancel_requested=False, pause_requested=False, manual_pause=True, message="Cancelled. Continue goes on from where it stopped, or delete the project.")
    except Paused as pause:
        write_state(clip_id, status="paused", message=str(pause), resume_after=pause.resume_after, manual_pause=pause.resume_after is None, pause_requested=False)
    except Exception as exc:  # the job boundary: keep the exact reason for the page
        if (pause := _quota_pause(exc)):
            write_state(clip_id, status="paused", message=str(pause), resume_after=pause.resume_after, manual_pause=False, pause_requested=False)
        else:
            write_state(clip_id, status="failed", message=str(exc), error=str(exc))


def resume_due() -> list[str]:
    """Restart paused projects whose Groq limit may have come back, and projects that were running when the server stopped. A pause the user asked for is never undone by itself."""
    resumed = []
    now = datetime.now(timezone.utc)
    for item in list_projects():
        if item["id"] in _running:
            continue
        state = read_state(item["id"])
        due = state.get("resume_after")
        if state.get("status") == "paused" and not state.get("manual_pause") and (not due or datetime.fromisoformat(due) <= now):
            resumed.append(item["id"]) if start(item["id"]) else None
        elif state.get("status") in ACTIVE:
            resumed.append(item["id"]) if start(item["id"]) else None
    return resumed


_scheduler: threading.Thread | None = None


def start_scheduler(interval_seconds: int = 120) -> None:
    global _scheduler
    if _scheduler and _scheduler.is_alive():
        return

    def loop() -> None:
        import time
        while True:
            try:
                resume_due()
            except Exception:  # a bad state file must not stop the scheduler
                pass
            time.sleep(interval_seconds)

    _scheduler = threading.Thread(target=loop, name="clips-scheduler", daemon=True)
    _scheduler.start()
