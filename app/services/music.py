"""Composes the background music and the sound-effect track for a video from its timeline.

Design rules, taken from measuring a professional story reel: almost all energy stays below 1 kHz so the voice leads;
the music is one continuous, deep bed (strings, a low drone, a slow pulse) that follows the story's tension instead of
playing a busy tune; effects are rare and only mark the biggest moments.

If you put your own licensed tracks in assets/music/<mood>/ they are used instead of the composed bed.
"""
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import synth
from .synth import SR, place

ACCENTS = ("boom", "sting", "epic", "rimshot", "chime", "ding", "none")
AUDIO_SUFFIXES = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
BASE_TENSION = 0.3


@dataclass(frozen=True)
class Mood:
    bpm: float
    chords: tuple[tuple[int, ...], ...]  # MIDI notes, lowest note is the root
    chord_beats: int
    pad_gain: float
    drone_gain: float
    melody: tuple[tuple[int | None, float], ...]  # (index into melody_pool or None for a rest, length in beats)
    melody_pool: tuple[int, ...]
    melody_gain: float
    pulse: str  # none | heart | driving | groove
    pulse_gain: float
    air_gain: float
    dark_cut: float  # low-pass (Hz) of the bed when the story is calm
    bright_cut: float  # ... and when it is tense
    reverb_seconds: float
    reverb_wet: float


MOODS: dict[str, Mood] = {
    # A harmonic minor: the raised seventh gives the Middle-Eastern spy-thriller tension
    "dark": Mood(
        66, ((45, 52, 57, 60), (41, 48, 53, 57), (40, 47, 52, 56), (45, 52, 57, 60)), 8, 0.60, 0.50,
        ((4, 6), (None, 2), (3, 4), (2, 4), (None, 4), (5, 4), (4, 2), (2, 2), (1, 8), (None, 4)),
        (57, 59, 60, 62, 64, 65, 68, 69, 71, 72), 0.22, "heart", 0.55, 0.08, 700, 1900, 3.2, 0.45,
    ),
    "horror": Mood(
        48, ((45, 46, 57, 58), (45, 46, 56, 58), (43, 46, 55, 58)), 16, 0.55, 0.60,
        (), (), 0.0, "heart", 0.70, 0.50, 480, 1300, 3.8, 0.50,
    ),
    "warm": Mood(
        72, ((48, 55, 60, 64), (45, 52, 57, 60), (41, 48, 53, 57), (43, 50, 55, 59)), 8, 0.60, 0.25,
        ((4, 4), (2, 4), (3, 6), (1, 2), (2, 4), (None, 4), (5, 4), (3, 4)),
        (60, 62, 64, 67, 69, 72, 74, 76), 0.22, "none", 0.0, 0.0, 900, 2200, 3.0, 0.45,
    ),
    "light": Mood(
        112, ((48, 55, 60, 64), (43, 50, 55, 59), (45, 52, 57, 60), (41, 48, 53, 57)), 4, 0.22, 0.0,
        (), (), 0.0, "groove", 0.50, 0.0, 1600, 2800, 1.2, 0.20,
    ),
    "epic": Mood(
        84, ((38, 45, 50, 53), (34, 41, 46, 50), (41, 48, 53, 57), (36, 43, 48, 52)), 8, 0.65, 0.45,
        ((4, 4), (5, 4), (7, 6), (None, 2), (6, 4), (4, 4), (3, 8)),
        (62, 64, 65, 67, 69, 70, 72, 74), 0.25, "driving", 0.55, 0.0, 750, 2000, 3.0, 0.40,
    ),
}


MOODS["calm"] = MOODS["warm"]  # the calm music (the folder assets/music/calm) takes the place of the old warm mood
MOOD_FOLDERS = {"warm": "calm", "calm": "warm"}


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def tension_curve(length: int, duration: float, accents: list[float], spans: list[tuple[float, float]]) -> np.ndarray:
    """How tense the story is at every moment (0.3 calm .. 1.0 climax): builds toward each big moment, eases after it."""
    t = np.arange(length) / SR
    env = np.full(length, BASE_TENSION)
    for at in accents:
        before = _smoothstep((t - (at - 9.0)) / 9.0) * (t <= at)
        after = (1.0 - 0.6 * _smoothstep((t - at) / 6.0)) * (t > at) * (t < at + 8.0)
        env = np.maximum(env, BASE_TENSION + 0.7 * (before + after))
    for start, end in spans:
        inside = _smoothstep((t - (start - 1.0)) / 1.0) * (1.0 - _smoothstep((t - end) / 1.5))
        env = np.maximum(env, BASE_TENSION + 0.4 * inside)
    resolve = 1.0 - 0.5 * _smoothstep((t - (duration - 5.0)) / 5.0)  # the ending settles
    return np.clip(env * resolve, 0.2, 1.0)


def _dip_before(length: int, accents: list[float]) -> np.ndarray:
    """Gain curve that pulls the music down just before each big moment and brings it back after the hit."""
    env = np.ones(length)
    for at in accents:
        start, hit, back = int((at - 0.45) * SR), int(at * SR), int((at + 1.0) * SR)
        if hit <= 0 or start >= length:
            continue
        start = max(0, start)
        down = np.linspace(1.0, 0.12, max(1, hit - start))
        env[start:hit] = np.minimum(env[start:hit], down[: min(len(down), length - start)])
        up_end = min(length, back)
        if hit < up_end:
            up = 0.12 + 0.88 * _smoothstep(np.linspace(0.0, 1.0, up_end - hit))
            env[hit:up_end] = np.minimum(env[hit:up_end], up)
    return env


def _library_tracks(library: Path | None, mood: str) -> list[Path]:
    if not library:
        return []
    for name in (mood, MOOD_FOLDERS.get(mood, mood)):  # "warm" (older stories) uses the calm folder
        folder = library / name
        if folder.is_dir():
            tracks = sorted(path for path in folder.iterdir() if path.suffix.lower() in AUDIO_SUFFIXES)
            if tracks:
                return tracks
    return []


def chosen_track(library: Path | None, mood_name: str, seed: int) -> Path | None:
    """The track render_music will use for this mood and seed (None: the composed music), so the video can credit it."""
    tracks = _library_tracks(library, mood_name)
    return tracks[seed % len(tracks)] if tracks else None


def _load_track(ffmpeg: str, path: Path) -> np.ndarray:
    result = subprocess.run(
        [shutil.which(ffmpeg) or ffmpeg, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
        capture_output=True, timeout=300, check=False,
    )
    if result.returncode != 0 or not result.stdout:
        raise RuntimeError(f"Could not read music file {path}: {result.stderr.decode(errors='ignore')[-300:]}")
    return np.frombuffer(result.stdout, dtype="<f4").astype(float)


def _loop_to(track: np.ndarray, length: int, crossfade: float = 2.0) -> np.ndarray:
    """Repeat a track until it fills `length`, blending each repeat into the next."""
    xf = min(int(crossfade * SR), len(track) // 3)
    out = track.copy()
    while len(out) < length:
        ramp = np.linspace(0.0, 1.0, xf)
        out = np.concatenate([out[:-xf], out[-xf:] * (1 - ramp) + track[:xf] * ramp, track[xf:]])
    return out[:length]


def render_music(
    mood_name: str, duration: float, accents: list[float], tense_spans: list[tuple[float, float]] | None = None,
    seed: int = 7, library: Path | None = None, ffmpeg: str = "ffmpeg", track: Path | None = None,
) -> np.ndarray:
    mood = MOODS.get(mood_name, MOODS["dark"])
    rng = np.random.default_rng(seed)
    length = int((duration + 2.0) * SR)
    tension = tension_curve(length, duration, accents, tense_spans or [])
    mix = np.clip((tension - BASE_TENSION) / (1.0 - BASE_TENSION), 0.0, 1.0)

    tracks = [track] if track and Path(track).is_file() else _library_tracks(library, mood_name)  # the track the user chose for this part wins
    if tracks:
        out = _loop_to(_load_track(ffmpeg, tracks[seed % len(tracks)]), length)
    else:
        beat = 60.0 / mood.bpm
        segment = mood.chord_beats * beat
        harmony = np.zeros(length)
        drone = np.zeros(length)

        # strings playing the chords, overlapping so one chord melts into the next
        index, at = 0, 0.0
        while at < duration + 2.0:
            chord = mood.chords[index % len(mood.chords)]
            place(harmony, synth.strings(synth.midi([n + 12 for n in chord]), segment + 2.4, rng, attack=2.2, release=2.6), at - 0.6, mood.pad_gain)
            if mood.drone_gain:
                root = chord[0] if chord[0] >= 40 else chord[0] + 12  # keep the drone where a phone speaker can play it
                place(drone, synth.sub_bass(float(synth.midi(root)), segment + 1.0, 1.2, 1.4), at - 0.2, mood.drone_gain)
                place(drone, synth.sub_bass(float(synth.midi(root - 12)), segment + 1.0, 1.2, 1.4), at - 0.2, mood.drone_gain * 0.4)
            index += 1
            at += segment

        # a slow legato line, like a cello, so the bed has a voice of its own
        if mood.melody and mood.melody_gain:
            at, k = 2.0, 0
            while at < duration:
                slot, beats = mood.melody[k % len(mood.melody)]
                k += 1
                if slot is not None:
                    note = mood.melody_pool[slot % len(mood.melody_pool)]
                    loudness = 0.6 + 0.4 * float(tension[min(length - 1, int(at * SR))])
                    place(harmony, synth.bowed_note(float(synth.midi(note)), beats * beat + 0.5, rng), at, mood.melody_gain * loudness)
                at += beats * beat

        # calm = dark and close, tense = more open
        dark, bright = synth.lowpass(harmony, mood.dark_cut), synth.lowpass(harmony, mood.bright_cut)
        bed = synth.reverb(dark * (1 - mix) + bright * mix, mood.reverb_seconds, mood.reverb_wet, rng)

        out = bed + drone * (0.6 + 0.4 * tension)
        if mood.air_gain:
            out += synth.air(rng, duration + 2.0)[:length] * mood.air_gain * (0.7 + 0.3 * tension[: min(length, int((duration + 2.0) * SR))].mean())
        out += _pulse_track(mood, rng, length, duration, tension)

    out = out * _dip_before(length, accents)
    out = synth.fade(out, 3.0, 0.0)
    end = min(length, int(duration * SR) + int(0.5 * SR))
    tail = min(end, int(3.5 * SR))
    out[end - tail:end] *= np.linspace(1.0, 0.0, tail)
    out[end:] = 0.0
    rms = float(np.sqrt(np.mean(out[: int(duration * SR)] ** 2))) or 1.0
    return np.clip(out * (0.08 / rms), -0.98, 0.98)


def _pulse_track(mood: Mood, rng: np.random.Generator, length: int, duration: float, tension: np.ndarray) -> np.ndarray:
    """The rhythmic heart of the bed: a felt heartbeat, war drums, or a light groove. It grows with the tension."""
    out = np.zeros(length)
    if mood.pulse == "none" or not mood.pulse_gain:
        return out
    beat = 60.0 / mood.bpm

    def at_time(seconds: float) -> float:
        return float(tension[min(length - 1, max(0, int(seconds * SR)))])

    if mood.pulse == "heart":
        sound = synth.heartbeat()
        at = 1.0
        while at < duration:
            place(out, sound, at, mood.pulse_gain * at_time(at) ** 2)
            at += beat
    elif mood.pulse == "driving":
        for bar in range(int(duration / (4 * beat)) + 1):
            base = bar * 4 * beat
            gain = mood.pulse_gain * at_time(base) ** 1.6
            for count, level in ((0, 1.0), (2, 0.7)):
                place(out, synth.taiko(rng), base + count * beat, gain * level)
            for count in (1, 3):
                place(out, synth.kick(), base + count * beat, gain * 0.3)
    elif mood.pulse == "groove":
        sixteenth = beat / 4
        for bar in range(int(duration / (4 * beat)) + 1):
            base = bar * 4 * beat
            gain = mood.pulse_gain
            root = float(synth.midi(mood.chords[int(base // (mood.chord_beats * beat)) % len(mood.chords)][0]))
            for step in (0, 8):
                place(out, synth.kick(), base + step * sixteenth, gain)
            for step in (4, 12):
                place(out, synth.clap(rng, 0.7), base + step * sixteenth, gain * 0.7)
            for count in range(8):
                place(out, synth.pluck(root, 0.4, 0.6), base + count * beat / 2, gain * 0.5)
            chord = [n + 12 for n in mood.chords[int(base // (mood.chord_beats * beat)) % len(mood.chords)]]
            for count in (1, 3):
                for note in chord[1:]:
                    place(out, synth.pluck(float(synth.midi(note)), 0.35, 0.5), base + count * beat + beat / 2, gain * 0.16)
    return out


TRANSITIONS = ("whoosh_up", "whoosh_down", "swish", "thump", "pluck", "chime")


def render_sfx(mood_name: str, accent: str, duration: float, cuts: list[float], accents: list[float], seed: int = 11) -> np.ndarray:
    """Rare, soft effects: a riser into a hit on the biggest moments, and a faint whoosh on a few scene changes."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int((duration + 2.0) * SR))

    # a few scene changes get a soft transition sound; the kind changes every time (never the same one twice in a row)
    kinds = TRANSITIONS if mood_name in ("dark", "horror", "epic") else ()  # calm, warm and light videos stay free of cut sounds
    last, previous = -99.0, ""
    for at in (cuts if kinds else []):
        if at < 4.0 or at - last < 10.0:
            continue
        kind = rng.choice([k for k in kinds if k != previous])
        previous, last = str(kind), at
        if kind in ("whoosh_up", "whoosh_down"):
            length, peak = 0.6, 0.35  # swells into the cut; its loudest point is the cut itself, never before it
            place(out, synth.swoosh(rng, length, rising=kind == "whoosh_up", peak=peak), at - length * peak, 0.20)
        elif kind == "swish":
            place(out, synth.swish(rng), at - 0.18, 0.16)
        elif kind == "thump":
            place(out, synth.thump(), at, 0.30)
        elif kind == "pluck":
            place(out, synth.pluck(float(synth.midi(72)), 0.7), at, 0.16)
            place(out, synth.pluck(float(synth.midi(79)), 0.8), at + 0.12, 0.13)
        elif kind == "chime":
            place(out, synth.chime(float(synth.midi(int(rng.choice([76, 79, 83])))), 1.6), at, 0.10)

    for at in accents:
        if accent in ("boom", "sting", "epic"):
            lead = min(2.4 if accent == "sting" else 2.0, at - 0.05)
            if lead > 0.6:
                place(out, synth.riser(rng, lead), at - lead - 0.02, 0.22)
            place(out, synth.boom(rng), at, 0.45 if accent != "sting" else 0.30)
            if accent == "sting":
                place(out, synth.sting(rng), at, 0.30)
            if accent == "epic":
                place(out, synth.chime(float(synth.midi(74)), 2.4), at + 0.05, 0.16)
                place(out, synth.chime(float(synth.midi(81)), 2.4), at + 0.12, 0.11)
        elif accent == "rimshot":
            place(out, synth.rimshot(rng), at, 0.35)
        elif accent == "chime":
            top, low = [(81, 76), (84, 79), (79, 74), (88, 83)][int(rng.integers(4))]  # a different pair of notes each time
            place(out, synth.chime(float(synth.midi(top)), 2.6), at, 0.22)
            place(out, synth.chime(float(synth.midi(low)), 2.6), at + 0.10, 0.15)
        elif accent == "ding":
            if rng.random() < 0.5:
                place(out, synth.chime(float(synth.midi(int(rng.choice([84, 86, 88])))), 1.6), at, 0.25)
            else:
                place(out, synth.pluck(float(synth.midi(int(rng.choice([76, 79, 83])))), 0.9), at, 0.22)

    return np.clip(out, -0.98, 0.98)  # no closing bell: the music itself fades out as the voice ends
