"""Sound effects that fit what happens in the story (rain and thunder in a storm, a crackling fire in the cave, footsteps when someone walks, a crowd on a busy street, the night air).

How it works:
  1. A small model reads the narration beat by beat and says which quiet background sound the scene has (a "bed": rain, wind, fire, water, crowd, night)
     and which single sounds happen on a beat (thunder, drip, footsteps, splash, spark, thud, rustle, bird, bell, gust, heartbeat, switch, horse, door). It is told to stay sparse.
  2. Every sound is taken from your own files in assets/sfx/<name>/ when there are some (for example from YouTube Studio > Audio library > Sound effects),
     otherwise the studio makes the sound itself (filtered noise and simple tones), so nothing is ever missing.
Beds sit quietly under the voice; single sounds are short. The result is added to the effects track of the mix.

Only real recordings are used by default (a sound without a file in its folder is simply left out, and the page says which ones are needed).
The studio's own made-up sounds are a fallback that has to be switched on (EXPLAINER_SYNTH_SFX=true)."""
import hashlib
import json
from pathlib import Path

import numpy as np
from pydantic import BaseModel

from . import synth
from .music import AUDIO_SUFFIXES, _load_track, _loop_to
from .synth import SR, bandpass, fade, highpass, lowpass, normalise, place

BEDS = ("rain", "wind", "fire", "water", "crowd", "night")
ONESHOTS = ("thunder", "drip", "footsteps", "splash", "spark", "thud", "rustle", "bird", "bell", "gust", "heartbeat", "switch", "horse", "door")
SEARCH = {  # what to type into YouTube Studio > Audio library > Sound effects
    "rain": "rain", "wind": "wind", "fire": "fire crackling", "water": "stream / river", "thunder": "thunder", "drip": "water drip", "footsteps": "footsteps",
    "splash": "splash", "spark": "spark / flint strike", "thud": "thud / impact", "rustle": "cloth rustle / paper", "bird": "birds", "bell": "bell", "gust": "wind gust",
    "crowd": "crowd murmur / street crowd", "night": "night ambience / crickets", "heartbeat": "heartbeat", "switch": "light switch click", "horse": "horse hooves / carriage", "door": "door creak",
}
BED_RMS = {"rain": 0.024, "wind": 0.022, "fire": 0.024, "water": 0.024, "crowd": 0.022, "night": 0.018}  # quiet: the voice and the music stay in front
SHOT_GAIN = {"thunder": 0.30, "drip": 0.22, "footsteps": 0.22, "splash": 0.25, "spark": 0.20, "thud": 0.28, "rustle": 0.16, "bird": 0.14, "bell": 0.14, "gust": 0.14, "heartbeat": 0.24, "switch": 0.22, "horse": 0.20, "door": 0.20}
MIN_BED_SECONDS = 6.0
CUES = {  # the beginning of the spoken words (Hindi and English) at which a single sound belongs
    "switch": ("स्विच", "बटन", "बल्ब", "switch", "bulb"), "heartbeat": ("धड़क", "दिल", "heart"), "footsteps": ("कदम", "क़दम", "चल", "दौड़", "लौट", "walk", "step", "ran"),
    "door": ("दरवाज़", "दरवाज", "खटखट", "पड़ोसी", "door", "knock"), "horse": ("घोड़", "बग्घी", "सड़क", "horse", "carriage"), "thud": ("लकड़ी", "गिर", "पत्थर", "मार", "fell", "hit", "log"),
    "rustle": ("बिस्तर", "चादर", "कपड़", "पन्न", "डायरि", "किताब", "काग़ज़", "कागज", "paper", "page", "bed"), "thunder": ("गरज", "बिजली", "तूफ़ान", "तूफान", "thunder", "storm"),
    "drip": ("टपक", "बूँद", "बूंद", "drip", "drop"), "splash": ("छपाक", "छप", "पानी", "splash"), "spark": ("चिंगारी", "चकमक", "रगड़", "spark", "flint"), "bird": ("चिड़ि", "पंछी", "पक्षी", "bird"),
    "bell": ("घंटी", "घंटा", "bell"), "gust": ("झोंक", "हवा", "gust", "wind"),
}
LEVELS_FILE = "levels.json"
LEVEL_RANGE = (0.3, 2.5)


def cue_time(name: str, span: dict) -> float | None:
    """When in a beat the word that names this sound is spoken (None: no such word, the sound goes at the start of the beat)."""
    for word in span.get("words", []):
        spoken = str(word.get("text", "")).lower()
        if any(spoken.startswith(cue) for cue in CUES.get(name, ())):
            return max(span["start"], float(word["start"]) - 0.05)
    return None


def levels(library: Path | None) -> dict[str, float]:
    """The user's loudness of each sound (1 = as designed), kept in assets/sfx/levels.json."""
    path = Path(library) / LEVELS_FILE if library else None
    if not path or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return {name: min(LEVEL_RANGE[1], max(LEVEL_RANGE[0], float(value))) for name, value in data.items() if name in (*BEDS, *ONESHOTS) and isinstance(value, (int, float))}


def set_level(library: Path, name: str, value: float) -> dict[str, float]:
    if name not in (*BEDS, *ONESHOTS):
        raise ValueError("Unknown sound")
    data = levels(library)
    data[name] = min(LEVEL_RANGE[1], max(LEVEL_RANGE[0], float(value)))
    Path(library).mkdir(parents=True, exist_ok=True)
    (Path(library) / LEVELS_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def read_plan(folder: Path) -> dict | None:
    path = folder / PLAN_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def set_beat(folder: Path, beats: list[dict], number: int, bed: str, sfx: list[str]) -> list[dict]:
    """The user's own choice for one line (a background sound and up to 2 single sounds). From then on the plan is the user's: it is never planned again by itself."""
    if number not in {beat["number"] for beat in beats}:
        raise IndexError(number)
    if bed not in (*BEDS, "") or any(name not in ONESHOTS for name in sfx):
        raise ValueError("Unknown sound")
    saved = read_plan(folder) or {"beats": []}
    plan = [entry for entry in saved["beats"] if entry["beat"] != number]
    chosen = list(dict.fromkeys(sfx))[:2]
    if bed or chosen:
        plan.append({"beat": number, "bed": bed, "sfx": chosen})
    plan.sort(key=lambda entry: entry["beat"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PLAN_FILE).write_text(json.dumps({"hash": _hash(beats), "manual": True, "beats": plan}, ensure_ascii=False), encoding="utf-8")
    return plan
PLAN_FILE = "sfx_plan.json"


# ---------------------------------------------------------------- made by the studio
def _rms_one(x: np.ndarray) -> np.ndarray:
    return x / (float(np.sqrt(np.mean(x ** 2))) or 1.0)


def _slow(rng: np.random.Generator, n: int, hz: float) -> np.ndarray:
    """A smooth random curve between 0 and 1 that changes about `hz` times a second."""
    raw = lowpass(rng.standard_normal(n), hz, order=2)
    raw = raw - raw.min()
    return raw / (raw.max() or 1.0)


def make_bed(name: str, seconds: float, rng: np.random.Generator) -> np.ndarray:
    """A loop-free background sound of any length, rms 1."""
    n = max(SR, int(seconds * SR))
    noise = rng.standard_normal(n)
    if name == "rain":
        out = bandpass(noise, 700, 7000) + 0.35 * lowpass(rng.standard_normal(n), 400)
        out *= 0.85 + 0.3 * _slow(rng, n, 0.6)
        for at in rng.integers(0, n - 400, int(seconds * 22)):  # single drops
            out[at:at + 300] += rng.standard_normal(300) * np.exp(-np.arange(300) / 40.0) * rng.uniform(0.5, 2.5)
        return _rms_one(out)
    if name == "wind":
        envelope = 0.25 + 0.75 * _slow(rng, n, 0.18)
        low, mid = bandpass(noise, 120, 700), bandpass(rng.standard_normal(n), 500, 1800)
        return _rms_one((low * (1 - envelope) + mid * envelope) * (0.5 + envelope))
    if name == "fire":
        out = 0.45 * lowpass(noise, 240) * (0.8 + 0.4 * _slow(rng, n, 0.5))
        shapes = []
        for _ in range(12):
            length = int(rng.uniform(0.006, 0.03) * SR)
            shapes.append(bandpass(rng.standard_normal(length + 64), 900, 6000)[:length] * np.exp(-np.arange(length) / (length / 4.0)))
        for at in rng.integers(0, n - 2000, int(seconds * 16)):
            shape = shapes[int(rng.integers(len(shapes)))]
            out[at:at + len(shape)] += shape * rng.exponential(0.9)
        return _rms_one(out)
    if name == "crowd":  # a murmur of many voices: speech-band noise that swells and falls, with now and then a louder voice
        out = bandpass(noise, 180, 1800) * (0.55 + 0.45 * _slow(rng, n, 0.8)) + 0.5 * bandpass(rng.standard_normal(n), 600, 3200) * (0.3 + 0.7 * _slow(rng, n, 2.5))
        return _rms_one(out)
    if name == "night":  # the quiet night air with crickets: chirps in short bursts over a soft breath of wind
        t = np.arange(n) / SR
        chirps = np.sin(2 * np.pi * 4300 * t) * (np.sin(2 * np.pi * 38 * t) > 0.2) * (np.sin(2 * np.pi * 1.6 * t + rng.uniform(0, 6)) > 0.1)
        return _rms_one(0.35 * lowpass(noise, 300) * (0.6 + 0.4 * _slow(rng, n, 0.2)) + 0.5 * chirps * (0.6 + 0.4 * _slow(rng, n, 0.3)))
    bands = ((300, 700), (600, 1400), (1200, 2800), (2400, 5000))  # water: several bands that flutter on their own
    out = sum(bandpass(rng.standard_normal(n), low, high) * (0.25 + 0.75 * _slow(rng, n, rng.uniform(3, 8))) for low, high in bands)
    return _rms_one(out)


def make_shot(name: str, rng: np.random.Generator) -> np.ndarray:
    """One single sound (peak about 0.9)."""
    def noise(seconds: float) -> np.ndarray:
        return rng.standard_normal(int(seconds * SR))

    def t(seconds: float) -> np.ndarray:
        return np.arange(int(seconds * SR)) / SR

    if name == "thunder":
        x = t(4.2)
        rumble = lowpass(noise(4.2), 170) * ((1 - np.exp(-x * 18)) * np.exp(-x * 0.9) + 0.5 * np.exp(-((x - 1.1) ** 2) * 4) + 0.35 * np.exp(-((x - 2.0) ** 2) * 3))
        crack = np.zeros_like(x)
        crack[:int(0.18 * SR)] = highpass(noise(0.18), 1500) * np.exp(-t(0.18) * 28)
        return normalise(synth.reverb(rumble * 3 + crack * 0.7, 1.6, 0.3, rng), 0.9)
    if name == "drip":
        out = np.zeros(int(1.1 * SR))
        for at, level in ((0.0, 1.0), (0.46, 0.55)):
            x = t(0.3)
            f = rng.uniform(900, 1400) * (1 + 0.5 * (1 - np.exp(-x * 40)))
            place(out, np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-x * 38), at, level)
        return normalise(synth.reverb(out, 0.6, 0.25, rng), 0.9)
    if name == "footsteps":
        out = np.zeros(int(2.6 * SR))
        at = 0.05
        for step in range(4):
            x = t(0.16)
            thump = lowpass(noise(0.16), 230) * np.exp(-x * 30) + 0.25 * bandpass(noise(0.16), 1200, 3500) * np.exp(-x * 55)
            place(out, thump, at, 1.0 if step % 2 == 0 else 0.8)
            at += rng.uniform(0.46, 0.56)
        return normalise(out, 0.9)
    if name == "splash":
        x = t(0.9)
        out = bandpass(noise(0.9), 400, 5000) * (1 - np.exp(-x * 80)) * np.exp(-x * 6.5)
        for at in rng.uniform(0.05, 0.5, 5):
            blip = t(0.04)
            place(out, np.sin(2 * np.pi * np.cumsum(500 + 5000 * blip) / SR) * np.exp(-blip * 60) * 0.5, float(at))
        return normalise(out, 0.9)
    if name == "spark":
        out = np.zeros(int(0.8 * SR))
        for at, level in ((0.0, 1.0), (0.07, 0.8), (0.16, 0.6)):
            place(out, bandpass(noise(0.03), 2500, 9000) * np.exp(-t(0.03) * 150), at, level)
        place(out, highpass(noise(0.7), 4000) * np.exp(-t(0.7) * 8), 0.02, 0.22)
        return normalise(out, 0.9)
    if name == "thud":
        x = t(0.5)
        body = np.sin(2 * np.pi * np.cumsum(45 + 40 * np.exp(-x * 25)) / SR) * np.exp(-x * 13)
        return normalise(fade(body + 0.5 * lowpass(noise(0.5), 300) * np.exp(-x * 38), 0.002, 0.05), 0.9)
    if name == "rustle":
        x = t(0.9)
        flutter = np.abs(lowpass(noise(0.9), 14))
        return normalise(bandpass(noise(0.9), 1500, 6000) * (flutter / (flutter.max() or 1.0)) * np.sin(np.pi * x / 0.9) ** 0.7, 0.9)
    if name == "bird":
        out = np.zeros(int(1.2 * SR))
        for at in (0.0, 0.2, 0.36, 0.7, 0.88):
            x = t(0.11)
            f = rng.uniform(3000, 3800) + rng.uniform(900, 1700) * (x / 0.11)
            chirp = np.sin(2 * np.pi * np.cumsum(f) / SR) * (1 + 0.4 * np.sin(2 * np.pi * 38 * x)) * np.sin(np.pi * x / 0.11) ** 2
            place(out, chirp, at, rng.uniform(0.6, 1.0))
        return normalise(out, 0.9)
    if name == "bell":
        return normalise(synth.chime(float(synth.midi(69)), 3.2), 0.9)
    if name == "heartbeat":
        out = np.zeros(int(3.2 * SR))
        for beat in range(3):
            place(out, synth.heartbeat(), 0.1 + beat * 1.0)
        return normalise(out, 0.9)
    if name == "switch":
        out = np.zeros(int(0.4 * SR))
        place(out, bandpass(noise(0.01), 2000, 9000) * np.exp(-t(0.01) * 400), 0.0)
        place(out, lowpass(noise(0.05), 500) * np.exp(-t(0.05) * 90), 0.012, 0.6)
        return normalise(out, 0.9)
    if name == "horse":
        out = np.zeros(int(3.0 * SR))
        at = 0.05
        for step in range(6):
            clop = bandpass(noise(0.12), 600, 2800) * np.exp(-t(0.12) * 45) + 0.5 * lowpass(noise(0.12), 220) * np.exp(-t(0.12) * 30)
            place(out, clop, at, 1.0 if step % 2 == 0 else 0.75)
            at += 0.42 + (0.1 if step % 2 else 0.0)
        return normalise(out, 0.9)
    if name == "door":
        x = t(1.4)
        glide = np.sin(2 * np.pi * np.cumsum(170 + 110 * np.sin(np.pi * x / 1.4) ** 2) / SR)
        creak = (glide + 0.5 * np.sin(2 * np.pi * np.cumsum(340 + 220 * np.sin(np.pi * x / 1.4) ** 2) / SR)) * np.sin(np.pi * x / 1.4) ** 0.8 * (0.5 + 0.5 * np.sin(2 * np.pi * 23 * x))
        return normalise(creak + 0.25 * bandpass(noise(1.4), 800, 3000) * np.sin(np.pi * x / 1.4), 0.9)
    x = t(2.4)  # gust
    return normalise(bandpass(noise(2.4), 150, 1400) * np.sin(np.pi * x / 2.4) ** 2, 0.9)


# ---------------------------------------------------------------- your own files win
def library_file(library: Path | None, name: str, seed: int) -> Path | None:
    folder = Path(library) / name if library else None
    if not folder or not folder.is_dir():
        return None
    files = sorted(path for path in folder.iterdir() if path.suffix.lower() in AUDIO_SUFFIXES)
    return files[seed % len(files)] if files else None


def count_files(library: Path | None, name: str) -> int:
    folder = Path(library) / name if library else None
    return sum(1 for path in folder.iterdir() if path.suffix.lower() in AUDIO_SUFFIXES) if folder and folder.is_dir() else 0


def bed_sound(name: str, seconds: float, library: Path | None, ffmpeg: str, seed: int, synth: bool = False) -> np.ndarray | None:
    """A background sound for `seconds`, rms-normalised and faded in and out. Your file; None when there is none (unless the studio may make it itself)."""
    path = library_file(library, name, seed)
    sound = None
    if path:
        try:
            sound = _rms_one(_loop_to(_load_track(ffmpeg, path), max(SR, int(seconds * SR)), crossfade=1.5))
        except RuntimeError:
            sound = None
    if sound is None:
        if not synth:
            return None
        sound = make_bed(name, seconds, np.random.default_rng(seed))
    return fade(sound, 1.4, 1.6)


def shot_sound(name: str, library: Path | None, ffmpeg: str, seed: int, synth: bool = False) -> np.ndarray | None:
    path = library_file(library, name, seed)
    if path:
        try:
            return fade(normalise(_load_track(ffmpeg, path)[: 6 * SR], 0.9), 0.003, 0.15)
        except RuntimeError:
            pass
    return make_shot(name, np.random.default_rng(seed)) if synth else None


def ensure_folders(library: Path | None) -> None:
    """One empty folder for every sound, so the user only has to drop files in (nothing is overwritten)."""
    if not library:
        return
    for name in (*BEDS, *ONESHOTS):
        (Path(library) / name).mkdir(parents=True, exist_ok=True)


def needs(plan: list[dict], library: Path | None) -> list[dict]:
    """The sounds a plan uses, how many times, and whether there is a file for each (status "available" or "needed")."""
    counts: dict[str, int] = {}
    previous, last_beat = "", 0
    for entry in plan:
        for name in entry["sfx"]:
            counts[name] = counts.get(name, 0) + 1
        if entry["bed"] and (entry["bed"] != previous or entry["beat"] != last_beat + 1):  # a bed that continues over several beats is one use
            counts[entry["bed"]] = counts.get(entry["bed"], 0) + 1
        previous, last_beat = entry["bed"], entry["beat"]
    rows = []
    for name, times in sorted(counts.items(), key=lambda item: (item[0] not in BEDS, item[0])):
        have = count_files(library, name)
        rows.append({"name": name, "kind": "background" if name in BEDS else "single", "times": times, "folder": f"assets/sfx/{name}", "have": have, "level": levels(library).get(name, 1.0),
                     "status": "available" if have else "needed", "search": SEARCH[name]})
    return rows


# ---------------------------------------------------------------- the plan: which sound where
class BeatSound(BaseModel):
    beat: int
    bed: str = ""
    sfx: list[str] = []
    certain: bool = False  # true only when the line itself says or shows this sound happening


class SoundPlan(BaseModel):
    beats: list[BeatSound] = []


PROMPT = f"""You are the sound editor of a story-telling explainer video. You get the narration beat by beat (number: line). For every beat decide which sounds the viewer would hear in the scene it describes.

BEDS (quiet continuous background, field `bed`): one of {', '.join(BEDS)}, or "" for none. A bed is the sound of the PLACE, so it is allowed even when the line does not name the sound, as long as the scene clearly has it: a storm or heavy rain = rain; a campfire, a hearth or candlelight = fire; a river, sea or waterfall = water; an open, windy place = wind; a busy street, a market, a crowd gathering or a city with many people = crowd; a quiet night outdoors or a dark village or room at night = night. Keep the SAME bed on every beat of that scene (it is one continuous sound) and "" for scenes without it. A bed belongs only to beats that SHOW a place; the narrator talking ABOUT research, studies, history facts, dates, numbers or comparisons gets "" even when the video as a whole is about the night or the street. Never one bed over most of the video: beds cover about a third of the beats at most, in separate scenes, and the bed changes when the place changes. `night` only for beats that are really at night in a place (a dark room, a village, a moonlit road).
SINGLE SOUNDS (field `sfx`, a list): from {', '.join(ONESHOTS)}. Put one on the beat where it really happens: thunder when a storm strikes, drip for water dripping, footsteps when someone walks, splash when something falls in water, spark when flint is struck or a fire starts, thud for a heavy fall, hit or a log put on the fire, rustle for cloth, bedding, leaves or paper, bird for birdsong, bell for a bell, gust for a strong blast of wind, heartbeat when the line speaks of a beating heart or pulse, switch for pressing a light switch or a lamp or bulb turning on, horse for horses, carriages or riders, door for a door opening, closing or a knock.
RULES: at most 2 single sounds per beat. Be sparse: about one beat in four gets a single sound, and many beats get nothing. When unsure about a single sound, choose nothing.
Field `certain`: true ONLY when the line itself says or clearly shows the action that makes a SINGLE sound (it says thunder rolled, he struck the flint, they walked, the heart beats, he pressed the switch). A metaphor, an explanation of how something works or a mood is NOT certain, and then `sfx` must be []. `spark` is only for flint or stone striking, or sparks flying from a fire; `thud` only for a real heavy fall, hit or log, never for a heartbeat or a figure of speech. Beds do not need `certain`.
Return ONLY the beats that have a bed or at least one single sound; leave every other beat out of the list (do not list empty beats).
Reply with JSON only."""


def _hash(beats: list[dict]) -> str:
    return hashlib.sha1("\n".join(f"{beat['number']}:{beat['text']}" for beat in beats).encode("utf-8")).hexdigest()[:16]


def clean_plan(items: list[BeatSound], numbers: set[int]) -> list[dict]:
    """Only known sounds, at most 2 per beat, and sparse: no more than 25% of the beats carry a single sound."""
    plan = []
    for item in items:
        if item.beat not in numbers:
            continue
        sounds = [name for name in dict.fromkeys(item.sfx) if name in ONESHOTS][:2] if item.certain else []
        plan.append({"beat": item.beat, "bed": item.bed if item.bed in BEDS else "", "sfx": sounds})
    with_sound = [entry for entry in plan if entry["sfx"]]
    limit = max(1, int(0.25 * len(numbers)))
    for entry in with_sound[limit:]:
        entry["sfx"] = []
    return sorted(plan, key=lambda entry: entry["beat"])


def plan_for(folder: Path, beats: list[dict], providers) -> list[dict]:
    """The sound plan of a video (made once and kept in audio/sfx_plan.json; made again only when the narration changed)."""
    from .llm import ask_json
    path = folder / PLAN_FILE
    key = _hash(beats)
    if path.is_file():
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("manual"):  # the user chose sounds by hand: their plan stays, also after the lines were edited
            numbers = {beat["number"] for beat in beats}
            return [entry for entry in saved["beats"] if entry["beat"] in numbers]
        if saved.get("hash") == key:
            return saved["beats"]
    items: list[BeatSound] = []
    for start in range(0, len(beats), 70):
        group = beats[start:start + 70]
        lines = [f"{beat['number']}: {' '.join(beat['text'].split())[:260]}" for beat in group]
        for attempt in range(3):  # the free model sometimes answers with an empty or broken JSON: ask again
            try:
                items += SoundPlan.model_validate_json(ask_json(providers, PROMPT, "\n".join(lines), SoundPlan.model_json_schema())).beats
                break
            except (RuntimeError, ValueError):
                if attempt == 2:
                    raise
    plan = clean_plan(items, {beat["number"] for beat in beats})
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hash": key, "beats": plan}, ensure_ascii=False), encoding="utf-8")
    return plan


def schedule(plan: list[dict], timeline: dict) -> tuple[list[tuple[float, str]], list[tuple[float, float, str]]]:
    """(time, sound) of every single sound and (start, end, bed) of every background sound, on the video clock."""
    events: list[tuple[float, str]] = []
    beds: list[list] = []
    for entry in plan:
        span = timeline["beats"].get(entry["beat"])
        if not span:
            continue
        for index, name in enumerate(entry["sfx"]):
            spoken = cue_time(name, span)  # on the word that names the sound; without such a word near the start of the line
            at = spoken if spoken is not None else span["start"] + 0.15 + index * 0.7
            if at < span["end"] - 0.2 or index == 0 or spoken is not None:
                events.append((round(at, 2), name))
        if entry["bed"]:
            if beds and beds[-1][2] == entry["bed"] and span["start"] - beds[-1][1] < 0.5:
                beds[-1][1] = span["end"]
            else:
                beds.append([span["start"], span["end"], entry["bed"]])
    kept = [(start, end, name) for start, end, name in beds if end - start >= MIN_BED_SECONDS]
    covered = sum(end - start for start, end, _ in kept)
    while kept and covered > 0.55 * timeline["total"]:  # never a video that is wall to wall ambience: the shortest ones go first
        shortest = min(kept, key=lambda item: item[1] - item[0])
        kept.remove(shortest)
        covered -= shortest[1] - shortest[0]
    return sorted(events), kept


def render(events: list[tuple[float, str]], beds: list[tuple[float, float, str]], duration: float, library: Path | None, ffmpeg: str, seed: int, synth: bool = False) -> np.ndarray:
    """All of it on one track as long as the video (plus the 2 s tail the other effects have). A sound without a file is left out unless `synth`."""
    out = np.zeros(int((duration + 2.0) * SR))
    loud = levels(library)
    for index, (start, end, name) in enumerate(beds):
        sound = bed_sound(name, end - start + 1.0, library, ffmpeg, seed + index, synth)
        if sound is not None:
            place(out, sound * BED_RMS[name] * loud.get(name, 1.0), max(0.0, start - 0.5), 1.0)
    for index, (at, name) in enumerate(events):
        sound = shot_sound(name, library, ffmpeg, seed + 100 + index, synth)
        if sound is not None:
            place(out, sound, at, SHOT_GAIN[name] * loud.get(name, 1.0))
    return np.clip(out, -0.98, 0.98)
