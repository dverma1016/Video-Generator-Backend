"""Mixes the narration with a composed (or your own) music bed and sparse effects, ducking the music under the voice."""
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

from .music import MOODS, chosen_track, render_music, render_sfx
from .synth import SR

# Per-mood music level before ducking; calibrated by measurement so that the music sits about 10 dB under the voice
# in pauses and about 18 dB under it while speaking. Effects are deliberately lower and have their own, stronger
# voice-keyed ducking. A door slam or thunder hit must never make a spoken word hard to understand.
MUSIC_GAIN = {"dark": 0.55, "horror": 0.55, "warm": 0.55, "calm": 0.55, "light": 0.50, "epic": 0.55}
SFX_GAIN = 0.42


def _run(command: list[str], label: str) -> None:
    result = subprocess.run(command, capture_output=True, text=True, timeout=900, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{label} failed: {(result.stderr or result.stdout)[-1200:]}")


def write_wav(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(pcm.tobytes())


SWELL_GAIN = 2.0  # +6 dB: in a dramatic pause the music rises into the silence
SWELL_RAMP = 0.6  # seconds to rise and to fall, so it never jumps


def swell_filter(spans) -> str:
    """An FFmpeg volume envelope that lifts the music by +6 dB inside each (start, end) span with soft edges. Empty when there are no spans."""
    if not spans:
        return ""
    bumps = [f"max(0,min(1,(t-{start - SWELL_RAMP:.3f})/{SWELL_RAMP}))*max(0,min(1,({end + SWELL_RAMP:.3f}-t)/{SWELL_RAMP}))" for start, end in spans]
    envelope = bumps[0]
    for bump in bumps[1:]:
        envelope = f"max({envelope},{bump})"
    return f",volume=eval=frame:volume='1+{SWELL_GAIN - 1}*({envelope})'"


class SoundDesigner:
    def __init__(self, ffmpeg: str, library: Path | None = None) -> None:
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.library = library

    def _music(self, mood: str, duration: float, accents: list[float], tense_spans: list[tuple[float, float]], seed: int, mood_spans) -> np.ndarray:
        """One mood for the whole video (as before), or a different music for every stretch of the story with a crossfade where the mood changes."""
        spans: list[list] = []
        for start, end, name, *chosen in mood_spans:  # a span may carry the track the user chose for that part of the story
            name = name if name in MOODS else mood
            track = chosen[0] if chosen and chosen[0] and Path(chosen[0]).is_file() else None
            if spans and spans[-1][2] == name and spans[-1][3] == track:
                spans[-1][1] = end
            else:
                spans.append([start, end, name, track])
        self.last_tracks = []
        if len(spans) == 1 and spans[0][3]:
            self.last_tracks = [spans[0][3].name]
            return render_music(spans[0][2], duration, accents, tense_spans, seed=seed, library=self.library, ffmpeg=self.ffmpeg, track=spans[0][3])
        if len(spans) <= 1:
            self.last_tracks = [t.name for t in [chosen_track(self.library, mood, seed)] if t]
            return render_music(mood, duration, accents, tense_spans, seed=seed, library=self.library, ffmpeg=self.ffmpeg)
        fade = 3.0  # seconds that two neighbouring moods overlap
        out = np.zeros(int((duration + 2.0) * SR))
        for i, (start, end, name, track) in enumerate(spans):
            first, last = i == 0, i == len(spans) - 1
            w0 = 0.0 if first else max(0.0, start - fade / 2)
            w1 = duration if last else min(duration, end + fade / 2)
            local_accents = [t - w0 for t in accents if w0 <= t < w1]
            local_tense = [(max(s, w0) - w0, min(e, w1) - w0) for s, e in tense_spans if e > w0 and s < w1]
            piece = render_music(name, w1 - w0, local_accents, local_tense, seed=seed + i, library=self.library, ffmpeg=self.ffmpeg, track=track)
            at = int(w0 * SR)
            out[at:at + len(piece)] += piece[: len(out) - at]
            used = track or chosen_track(self.library, name, seed + i)
            if used and used.name not in self.last_tracks:
                self.last_tracks.append(used.name)
        return np.clip(out, -0.98, 0.98)

    def mix(
        self, voice: Path, destination: Path, *, duration: float, cuts: list[float], accents: list[float],
        tense_spans: list[tuple[float, float]], mood: str, accent: str, work_dir: Path, seed: int = 7, swell_spans: list[tuple[float, float]] = (),
        mood_spans: list[tuple[float, float, str]] = (), with_effects: bool = True, foley: np.ndarray | None = None,
    ) -> Path:
        """Voice + ducked music + effects in one wav. Times are in seconds on the video clock."""
        mood = mood if mood in MOODS else "dark"
        music, effects = work_dir / "music.wav", work_dir / "effects.wav"
        write_wav(music, self._music(mood, duration, accents if with_effects else [], tense_spans, seed, mood_spans))
        fx = render_sfx(mood, accent, duration, cuts, accents, seed=seed + 4) if with_effects else np.zeros(int((duration + 2.0) * SR))
        if with_effects and foley is not None:  # the sounds that fit the story (rain, fire, footsteps...) go on the same track
            fx = np.clip(fx + foley[: len(fx)] if len(foley) >= len(fx) else fx + np.pad(foley, (0, len(fx) - len(foley))), -0.98, 0.98)
        write_wav(effects, fx)
        filters = (
            "[0:a]treble=g=-3:f=5000:t=q:w=0.7,bass=g=1.5:f=180:t=q:w=0.7,equalizer=f=2800:t=q:w=0.8:g=-2,asplit=3[voice][music_key][effects_key];"  # tame bright sibilance, add chest
            f"[1:a]volume={MUSIC_GAIN.get(mood, 1.5)}{swell_filter(swell_spans)}[music];"
            "[music][music_key]sidechaincompress=threshold=0.03:ratio=2.2:attack=20:release=450:makeup=1[ducked];"
            f"[2:a]volume={SFX_GAIN},alimiter=limit=0.72:level=0[effects_raw];"
            "[effects_raw][effects_key]sidechaincompress=threshold=0.02:ratio=8:attack=5:release=280:makeup=1[effects];"
            "[voice][ducked][effects]amix=inputs=3:normalize=0:duration=first,"
            "acompressor=threshold=0.2:ratio=2:attack=15:release=250:makeup=1.1,"  # steady like a broadcast mix
            "loudnorm=I=-14:TP=-1.0:LRA=7,alimiter=limit=0.95:level=0[out]"  # YouTube Shorts broadcast standard (-14 LUFS)
        )
        _run([
            self.ffmpeg, "-y", "-i", str(voice), "-i", str(music), "-i", str(effects),
            "-filter_complex", filters, "-map", "[out]", "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", str(destination),
        ], "Audio mix")
        return destination
