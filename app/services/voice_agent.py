"""Narration: expressive multi-voice speech (Gemini TTS, or edge-tts as a lighter fallback) with word-level timings."""
import asyncio
import base64
import difflib
import json
import re
import shutil
import subprocess
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import httpx

SAMPLE_RATE = 44100
MAX_BLOCK_CHARS = 320
GEMINI_MIN_INTERVAL = 13.0  # free-tier TTS allows only a handful of calls per minute

EDGE_VOICES = {"male": "en-US-AndrewNeural", "female": "en-US-AvaNeural"}
EDGE_VOICES_BY_LANGUAGE = {"en": EDGE_VOICES, "hi": {"male": "hi-IN-MadhurNeural", "female": "hi-IN-SwaraNeural"}}
LANGUAGE_NAMES = {"en": "English", "hi": "Hindi"}
CHECK_URL = "https://api.groq.com/openai/v1/audio/transcriptions"  # the free speech-to-text used to listen to every take before it is kept
CHECK_MODEL = "whisper-large-v3-turbo"
MAX_TAKES = 3  # a take that fails the check is recorded again, this many times at the most
DEVANAGARI = re.compile(r"[\u0900-\u097F]")
LATIN = re.compile(r"[A-Za-z]")


class VoicePaused(RuntimeError):
    """Gemini voice is out of quota (or overloaded) and this studio was told not to switch to another voice: try again later."""


def judge_take(heard_text: str, heard_language: str, script: str, language: str) -> str:
    """Compare what a recorded take says with what it should say. Returns "" when it is the right language and the right amount of words, otherwise why not (a take in the wrong language, a test phrase, a half-read or doubled text)."""
    heard_words = [w for w in heard_text.split() if re.search(r"\w", w)]
    if not heard_words:
        return "nothing could be heard in it"
    devanagari, latin = len(DEVANAGARI.findall(heard_text)), len(LATIN.findall(heard_text))
    if language == "hi" and (heard_language.lower() == "english" or (latin + devanagari >= 12 and latin > devanagari)):
        return "it was spoken in English, not Hindi"
    if language == "en" and devanagari > latin:
        return "it was spoken in Hindi, not English"
    expected = len(_words(script))
    if expected >= 5 and not 0.5 * expected <= len(heard_words) <= 1.8 * expected:
        return f"it says {len(heard_words)} words, the script has {expected}"
    return ""


@dataclass
class VoiceBlock:
    """Consecutive beats by one speaker, synthesized in a single call (the free Gemini tier allows few calls per day)."""

    index: int
    speaker: str
    pause_before: float
    deliveries: list[str] = field(default_factory=list)
    beats: list[int] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.texts)

    @property
    def delivery(self) -> str:
        if not self.deliveries:
            return "calm, warm storytelling"
        if len(self.deliveries) == 1:
            return self.deliveries[0]
        return self.deliveries[0] + ", shifting to " + ", then ".join(self.deliveries[1:])

    @property
    def key(self) -> str:
        import hashlib

        return hashlib.sha1(f"{self.speaker}|{self.delivery}|{self.text}".encode("utf-8")).hexdigest()


def build_blocks(beats: list[dict], split_on_mood: bool = False, max_chars: int | None = None) -> list[VoiceBlock]:
    """beats: dicts with beat_number, speaker, text, delivery, pause_before (already in story order).

    With split_on_mood every change of delivery note starts a new take, so each situation is performed on its own."""
    blocks: list[VoiceBlock] = []
    for beat in beats:
        current = blocks[-1] if blocks else None
        if (
            current is None
            or current.speaker != beat["speaker"]
            or len(current.text) + len(beat["text"]) > (max_chars or MAX_BLOCK_CHARS)
            or beat.get("pause_before", 0) >= 0.5
            or (split_on_mood and beat["delivery"] not in current.deliveries)
        ):
            current = VoiceBlock(len(blocks) + 1, beat["speaker"], float(beat.get("pause_before", 0)))
            blocks.append(current)
        if beat["delivery"] not in current.deliveries:
            current.deliveries.append(beat["delivery"])
        current.beats.append(beat["beat_number"])
        current.texts.append(beat["text"])
    return blocks


def split_names(value: str) -> list[str]:
    return [name.strip() for name in value.split(",") if name.strip()]


def assign_voices(characters: list[dict], narrator_voice: str, male: list[str], female: list[str]) -> dict[str, str]:
    """Map speaker ids to distinct voices by gender; the narrator keeps its own voice."""
    voices = {"narrator": narrator_voice}
    pools = {"male": [v for v in male if v != narrator_voice] or male, "female": [v for v in female if v != narrator_voice] or female}
    used = {"male": 0, "female": 0}
    for character in characters:
        gender = character.get("gender", "male")
        gender = gender if gender in pools else "male"
        pool = pools[gender]
        voices[character["character_id"]] = pool[used[gender] % len(pool)]
        used[gender] += 1
    return voices


SLOW_CUES = ("whisper", "hush", "slow", "ominous", "dread", "grave", "somber", "reflective", "tender", "soft", "sad", "trembl", "chill", "quiet")
FAST_CUES = ("excit", "energetic", "panic", "urgent", "rushed", "shout", "frantic", "playful", "quick", "breathless", "brisk", "triumph")


TENSE_CUES = ("whisper", "hush", "ominous", "dread", "tense", "trembl", "chill", "fear", "panic", "urgent", "shock", "breathless", "terrif")


def is_tense(delivery: str) -> bool:
    """True for performance notes that call for a heartbeat under the line."""
    text = delivery.lower()
    return any(cue in text for cue in TENSE_CUES)


WHISPER_CUES = ("whisper", "hush", "breath", "murmur")


def is_whisper(delivery: str) -> bool:
    return any(cue in delivery.lower() for cue in WHISPER_CUES)


def tone_filter(whisper: bool) -> str:
    """Mastering for every take: a de-esser to soften harsh S sounds, and a darker roll-off for whispers, whose breath is mostly hiss."""
    chain = "deesser=i=0.3:m=0.5:f=0.5"
    return chain + ",lowpass=f=6800,treble=g=-5:f=4500:t=q:w=0.7" if whisper else chain


def pace_for(delivery: str, base: float) -> float:
    """Speech speed for the situation: slower for dread and tenderness, faster for panic and excitement."""
    text = delivery.lower()
    if any(cue in text for cue in FAST_CUES):
        return min(1.25, base + 0.08)
    if any(cue in text for cue in SLOW_CUES):
        return max(0.95, base - 0.12)
    return base


def direction_prompt(profile: str, delivery: str, text: str, language: str = "English") -> str:
    """What the voice model is asked to perform: who is speaking, the emotion of this moment, then the lines."""
    who = f"You are voicing {profile}. " if profile else ""
    accent = (
        "Speak as one native Hindi speaker from India with the same voice, accent and energy in every part: pronounce every English-origin word (science, hormone, brain) exactly "
        "as a Hindi speaker says it, never in an English or American accent. "
    ) if language == "Hindi" else ""
    return (
        f"{who}Perform these lines in natural spoken {language} like a gifted human voice actor: breathe, pause and let the emotion of the moment show. "
        "Use exactly one consistent speaker voice for this entire take. Quotation marks are narration: never imitate, introduce or switch to another speaker for quoted dialogue. "
        "Return speech only. Do not add music, a chime, a beep, an outro sound, ambience or any other sound effect before or after the words. End cleanly after the final word. "
        f"{accent}"
        f"Direction: {delivery}.\n\n{text}"
    )


def _words(text: str) -> list[str]:
    return [word for word in text.split() if re.search(r"\w", word)]


def _norm(word: str) -> str:
    return re.sub(r"[^\w]", "", word.replace("़", ""))


def align_words(script_words: list[str], heard: list[dict], duration: float) -> list[dict]:
    """Give every script word a start/end time using what a speech recogniser heard in the same audio."""
    count = len(script_words)
    if not count:
        return []
    if heard:
        span_start, span_end = max(0.0, heard[0]["start"]), min(duration, heard[-1]["end"])
    else:
        span_start, span_end = 0.0, duration
    span_end = max(span_end, span_start + 0.2)
    starts: list[float | None] = [None] * count
    if heard:
        matcher = difflib.SequenceMatcher(None, [_norm(w) for w in script_words], [_norm(h["word"]) for h in heard], autojunk=False)
        for tag, a1, a2, b1, b2 in matcher.get_opcodes():
            if tag == "equal" or (tag == "replace" and a2 - a1 == b2 - b1):  # same word, or one misheard word in the same slot
                for offset in range(a2 - a1):
                    starts[a1 + offset] = float(heard[b1 + offset]["start"])
    known = [(i, float(value)) for i, value in enumerate(starts) if value is not None]
    weights = [len(_norm(word)) + 2.0 for word in script_words]

    def spread(lo: int, hi: int, t_lo: float, t_hi: float) -> None:
        total = sum(weights[lo:hi]) or 1.0
        cursor = t_lo
        for i in range(lo, hi):
            starts[i] = cursor
            cursor += (t_hi - t_lo) * weights[i] / total

    if len(known) < max(2, count // 5):
        spread(0, count, span_start, span_end)  # too little overlap with the recogniser: even spread by word length
    else:
        points = [(-1, span_start)] + known + [(count, span_end)]
        for (left, left_time), (right, right_time) in zip(points, points[1:]):
            if right - left > 1:
                first_free = left_time + (min(0.4, 0.06 * weights[left]) if left >= 0 else 0.0)
                spread(left + 1, right, min(first_free, right_time), right_time)
    times = [float(value or 0.0) for value in starts]
    for i in range(1, count):
        times[i] = max(times[i], times[i - 1] + 0.04)
    result = []
    for i, word in enumerate(script_words):
        gap_end = times[i + 1] if i + 1 < count else span_end
        spoken = min(gap_end, times[i] + max(0.25, 0.09 * len(_norm(word)) + 0.15))  # a pause after a word does not extend it
        result.append({"text": word, "start": round(times[i], 3), "end": round(max(spoken, times[i] + 0.08), 3)})
    return result


def speech_segments(path: Path, floor_db: float = -42.0, min_gap: float = 0.14) -> list[tuple[float, float]]:
    """Where speech actually sounds in a take: (start, end) runs separated by silences of at least `min_gap` seconds."""
    with wave.open(str(path), "rb") as handle:
        rate, raw = handle.getframerate(), handle.readframes(handle.getnframes())
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    hop = max(1, rate // 100)  # 10 ms frames
    count = len(samples) // hop
    if count < 3:
        return []
    rms = np.sqrt((samples[: count * hop].reshape(count, hop) ** 2).mean(axis=1) + 1e-12)
    loud = 20 * np.log10(rms) > floor_db
    runs: list[list[float]] = []
    for index in np.flatnonzero(loud):
        at = index * hop / rate
        if runs and at - runs[-1][1] < min_gap:
            runs[-1][1] = at + hop / rate
        else:
            runs.append([at, at + hop / rate])
    return [(float(a), float(b)) for a, b in runs if b - a >= 0.05]


def align_in_speech(script_words: list[str], segments: list[tuple[float, float]], duration: float) -> list[dict]:
    """Word times without a recogniser: words share the time the voice is really sounding (pauses are skipped), weighted by length."""
    count = len(script_words)
    if not count:
        return []
    if not segments:
        segments = [(0.0, max(duration, 0.2))]
    weights = [len(_norm(word)) + 2.0 for word in script_words]
    voiced = sum(b - a for a, b in segments)
    total = sum(weights)

    def to_clock(voiced_time: float) -> float:
        for a, b in segments:
            if voiced_time <= b - a:
                return a + voiced_time
            voiced_time -= b - a
        return segments[-1][1]

    result, used = [], 0.0
    for word, weight in zip(script_words, weights):
        share = voiced * weight / total
        start, end = to_clock(used), to_clock(used + share)
        result.append({"text": word, "start": round(start, 3), "end": round(max(end, start + 0.08), 3)})
        used += share
    return result


def _run(command: list[str], label: str) -> None:
    result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{label} failed: {(result.stderr or result.stdout)[-800:]}")


CLEANUP = "speech-only-v2"  # v2: also cuts the model's fixed outro burst that the first cleaner missed


def outro_cut(samples: np.ndarray, rate: int) -> int | None:
    """Where to cut a take that ends with the speech model's fixed outro burst (about 0.15-0.25 s: loud sound, a gap of digital silence, more sound), or None.
    Real speech never reaches digital silence (below -75 dB), so that gap in the last 0.4 s, with only a short sound after it, is the sign. The cut is at the start of the dip before the burst."""
    frame = max(1, round(rate * 0.01))
    count = len(samples) // frame
    if count < 60:
        return None
    rms = 20 * np.log10(np.sqrt((samples[: count * frame].reshape(count, frame) ** 2).mean(axis=1)) + 1e-9)
    floor = count - 40
    gap = [i for i in range(floor, count - 3) if rms[i] < -75]
    if not gap:
        return None
    first = gap[0]
    if count - gap[-1] > 30:  # more than 0.3 s of sound after the gap: that is speech, not a burst
        return None
    index = first
    while index > floor and rms[index - 1] < -40:  # the near-silent edge of the gap
        index -= 1
    run = 0
    while index > floor and run < 8 and rms[index - 1] > -32:  # the loud first part of the burst
        index -= 1
        run += 1
    dip = 0
    while index > floor and dip < 8 and rms[index - 1] <= -32:  # the quiet dip between the last word and the burst
        index -= 1
        dip += 1
    cut = (index + 2) * frame
    return cut if cut >= round(rate * 0.2) else None


def clean_voice_ending(path: Path) -> bool:
    """Remove a short isolated TTS outro burst, then make the voice end at zero.

    Some speech models append a 0.1-0.3 second noise after a clear silence.
    Silence trimming cannot remove it because the burst itself is loud. Only a
    suspicious loud file ending is eligible for removal, so normal final words
    and room tone keep their duration. Every take gets a short anti-click fade.
    """
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if channels != 1 or width != 2 or not frames:
        return False

    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    frame_size = max(1, round(rate * 0.01))
    frame_count = len(samples) // frame_size
    removed = False
    burst = outro_cut(samples, rate)
    if burst is not None:
        samples = samples[:burst]
        removed = True
        frame_count = len(samples) // frame_size
    if not removed and frame_count >= 20:
        framed = samples[: frame_count * frame_size].reshape(frame_count, frame_size)
        rms = np.sqrt((framed ** 2).mean(axis=1) + 1e-12)
        ending = samples[-max(1, round(rate * 0.05)):]
        ending_rms = float(np.sqrt(np.mean(ending ** 2) + 1e-12))
        suspicious_ending = ending_rms > 10 ** (-35 / 20) or abs(float(samples[-1])) > 0.02
        if suspicious_ending:
            quiet = rms < 10 ** (-48 / 20)
            search_start = max(0, frame_count - 100)
            runs: list[tuple[int, int]] = []
            start: int | None = None
            for index in range(search_start, frame_count):
                if quiet[index] and start is None:
                    start = index
                elif not quiet[index] and start is not None:
                    if index - start >= 6:  # at least 60 ms separates speech and the burst
                        runs.append((start, index))
                    start = None
            candidates = [(a, b) for a, b in runs if 3 <= frame_count - b <= 40]
            if candidates:
                gap_start, _ = candidates[-1]
                keep_until = min(len(samples), (gap_start + 5) * frame_size)
                if keep_until >= round(rate * 0.2):
                    samples = samples[:keep_until]
                    removed = True

    fade_length = min(len(samples), max(1, round(rate * 0.06)))
    samples[-fade_length:] *= np.linspace(1.0, 0.0, fade_length, dtype=np.float32)
    encoded = np.clip(np.rint(samples * 32768.0), -32768, 32767).astype(np.int16).tobytes()
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(encoded)
    return removed


class VoiceStudio:
    def __init__(
        self, *, engine: str, ffmpeg: str, ffprobe: str, gemini_key: str, gemini_model: str, openai_key: str,
        voices: dict[str, str], genders: dict[str, str], speed: float = 1.0, fallback_models: list[str] | None = None,
        profiles: dict[str, str] | None = None, language: str = "en", allow_edge_fallback: bool = True, speaking_rate: float | None = None,
        verify_key: str = "",
    ) -> None:
        self.natural_pace = False  # True: every take keeps the speed it was spoken at (no tempo change for the mood); set by the long/short pipeline for new projects
        self.verify_key = verify_key  # a Groq key: when set, every take is listened to and checked against the script (empty: no check)
        self.speaking_rate = speaking_rate  # words a second while speaking: when set, every take is sped up or slowed down to this (Gemini's pace changes a lot from take to take)
        self.language = language if language in LANGUAGE_NAMES else "en"
        self.edge_voices = EDGE_VOICES_BY_LANGUAGE[self.language]
        self.allow_edge_fallback = allow_edge_fallback
        self.engine = engine
        self.speed = min(1.3, max(0.8, speed))
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.ffprobe = shutil.which(ffprobe) or ffprobe
        self.gemini_key = gemini_key
        self.gemini_models = [gemini_model] + [m for m in (fallback_models or []) if m != gemini_model]
        self.exhausted: set[str] = set()
        self.openai_key = openai_key
        self.voices = voices
        self.profiles = profiles or {}
        self.genders = genders
        self._last_gemini_call = 0.0
        self.last_model = ""  # the Gemini voice model that made the latest take (stored with it, so a weaker fallback model can be spotted)
        self._gemini_pause = 0.0  # monotonic time until which Gemini voice is skipped after it failed

    # ----- speech synthesis
    def _gemini_pcm(self, text: str, voice: str, delivery: str, profile: str = "", plain: bool = False) -> tuple[bytes, int]:
        if not self.gemini_key:
            raise RuntimeError("GEMINI_API_KEY is empty. Create a key at aistudio.google.com and put it in .env")
        words = len(_words(text))
        prompts = [text] if plain else [direction_prompt(profile, delivery, text, LANGUAGE_NAMES[self.language]), text]  # a take that was rejected is asked again with the plain text
        last_detail = ""
        for prompt in prompts:
            for attempt in range(8):
                model = next((m for m in self.gemini_models if m not in self.exhausted), None)
                if model is None:
                    raise RuntimeError(
                        "Every Gemini voice model has used its free daily quota (about 10 calls per model per day). "
                        "Enable billing on the Gemini key, wait until tomorrow, or set VOICE_ENGINE=edge for a flatter voice now. "
                        "Finished voice blocks are kept, so Retry continues where it stopped."
                    )
                wait = GEMINI_MIN_INTERVAL - (time.monotonic() - self._last_gemini_call)
                if wait > 0:
                    time.sleep(wait)
                self._last_gemini_call = time.monotonic()
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                body = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}},
                }
                try:
                    response = httpx.post(url, headers={"x-goog-api-key": self.gemini_key}, json=body, timeout=180)
                except httpx.HTTPError as exc:
                    last_detail = str(exc)
                    time.sleep(5 * (attempt + 1))
                    continue
                if response.status_code == 429 and "PerDay" in response.text:
                    self.exhausted.add(model)  # daily quota of this model is gone: move to the next voice model
                    continue
                if response.status_code in (429, 500, 503):
                    last_detail = f"{response.status_code}: {response.text[:200]}"
                    if attempt >= 2:  # still overloaded after a few waits: let the caller switch to the backup voice instead of waiting for minutes
                        raise RuntimeError(f"Gemini voice is overloaded ({last_detail})")
                    time.sleep(15 * (attempt + 1))
                    continue
                if response.status_code in (400, 404) and model != self.gemini_models[0]:
                    self.exhausted.add(model)  # a fallback model that this key cannot use
                    continue
                if response.status_code >= 400:
                    raise RuntimeError(f"Gemini TTS failed ({response.status_code}): {response.text[:400]}")
                parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                inline = next((part.get("inlineData") for part in parts if part.get("inlineData")), None)
                if not inline:
                    last_detail = "no audio in response"
                    continue
                rate_match = re.search(r"rate=(\d+)", inline.get("mimeType", ""))
                rate = int(rate_match.group(1)) if rate_match else 24000
                pcm = base64.b64decode(inline["data"])
                seconds = len(pcm) / 2 / rate
                if seconds > max(6.0, words * 1.1) and prompt is not text:
                    last_detail = "model read the direction aloud"
                    break  # retry with the plain text
                self.last_model = model
                return pcm, rate
        raise RuntimeError(f"Gemini TTS failed after retries ({last_detail}).")

    def _edge_audio(self, text: str, gender: str, destination: Path) -> list[dict]:
        import edge_tts

        async def run() -> list[dict]:
            communicate = edge_tts.Communicate(text, self.edge_voices.get(gender, self.edge_voices["male"]), boundary="WordBoundary")
            heard: list[dict] = []
            with destination.open("wb") as handle:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        handle.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        start = chunk["offset"] / 1e7
                        heard.append({"word": chunk["text"], "start": start, "end": start + chunk["duration"] / 1e7})
            return heard

        last: Exception | None = None
        for attempt in range(3):
            try:
                return asyncio.run(run())
            except Exception as exc:  # network errors from edge-tts are varied
                last = exc
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"edge-tts failed (internet needed): {last}") from last

    # ----- audio polish and timing
    def _polish(self, source: Path, destination: Path) -> None:
        chain = (
            "silenceremove=start_periods=1:start_threshold=-48dB:start_silence=0.04,"
            "areverse,silenceremove=start_periods=1:start_threshold=-48dB:start_silence=0.10,areverse,"
            "highpass=f=75,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=90:makeup=2,"
            "loudnorm=I=-16:TP=-1.5:LRA=9"
        )
        _run([self.ffmpeg, "-y", "-i", str(source), "-af", chain, "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(destination)], "Audio polish")
        clean_voice_ending(destination)

    def duration(self, path: Path) -> float:
        result = subprocess.run(
            [self.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        try:
            return float(result.stdout.strip())
        except ValueError as exc:
            raise RuntimeError(f"Could not measure audio duration of {path}") from exc

    def _transcribe_words(self, audio: Path) -> list[dict]:
        if not self.openai_key:
            return []
        for attempt in range(3):
            try:
                response = httpx.post(
                    "https://api.openai.com/v1/audio/transcriptions", headers={"Authorization": f"Bearer {self.openai_key}"},
                    data={"model": "whisper-1", "response_format": "verbose_json", "timestamp_granularities[]": "word", "language": "hi"},
                    files={"file": (audio.name, audio.read_bytes(), "audio/wav")}, timeout=180,
                )
            except httpx.HTTPError:
                time.sleep(3 * (attempt + 1))
                continue
            if response.status_code == 200:
                return [{"word": w["word"], "start": w["start"], "end": w["end"]} for w in response.json().get("words", [])]
            if response.status_code not in (429, 500, 502, 503):
                break
            time.sleep(4 * (attempt + 1))
        return []  # timings fall back to an even spread over the audio

    def synthesize(self, block: VoiceBlock, directory: Path) -> dict:
        """Record (or reuse) a block, then apply the pace. Returns {'wav', 'duration', 'words'}."""
        result = self._record(block, directory)
        speed = self._speed_for_rate(block, result) if self.speaking_rate else self.speed if self.natural_pace else pace_for(block.delivery, self.speed)
        whisper = is_whisper(block.delivery)
        fast = directory / f"block_{block.index:03d}.x{round(speed * 100)}{'w' if whisper else ''}d.wav"
        if not fast.is_file() or fast.stat().st_mtime < Path(result["wav"]).stat().st_mtime:
            _run([self.ffmpeg, "-y", "-i", str(result["wav"]), "-af", f"atempo={speed:.3f},{tone_filter(whisper)}", "-c:a", "pcm_s16le", str(fast)], "Voice pace and tone")
        words = [{**w, "start": w["start"] / speed, "end": w["end"] / speed} for w in result["words"]]
        return {**result, "wav": fast, "duration": result["duration"] / speed, "words": words}

    def _speed_for_rate(self, block: VoiceBlock, result: dict) -> float:
        """The tempo that brings this take to the wanted words-a-second while it is speaking (pauses do not count), within a range that still sounds natural."""
        voiced = sum(end - start for start, end in speech_segments(Path(result["wav"])))
        words = len(_words(block.text))
        if voiced < 1.0 or not words or not self.speaking_rate:
            return 1.0
        return round(min(1.15, max(0.85, self.speaking_rate / (words / voiced))), 3)

    def _voice_name(self, block: VoiceBlock) -> str:
        return self.voices.get(block.speaker, "Algenib") if self.engine == "gemini" else self.genders.get(block.speaker, "male")

    def _listen(self, wav: Path) -> tuple[str, str] | None:
        """What a take says and in which language, heard by the free Groq speech-to-text. None when it could not be listened to (then the take is kept as it is)."""
        for attempt in range(3):
            try:
                response = httpx.post(CHECK_URL, headers={"Authorization": f"Bearer {self.verify_key}"}, timeout=180,
                                      data={"model": CHECK_MODEL, "response_format": "verbose_json", "temperature": "0"}, files={"file": (wav.name, wav.read_bytes(), "audio/wav")})
            except httpx.HTTPError:
                time.sleep(3 * (attempt + 1))
                continue
            if response.status_code == 200:
                data = response.json()
                return str(data.get("text", "")), str(data.get("language", ""))
            if response.status_code not in (429, 500, 502, 503):
                return None
            time.sleep(6 * (attempt + 1))
        return None

    def _verify(self, wav: Path, block: VoiceBlock) -> str:
        """"" when the take is what the script says (or could not be checked), otherwise why it is not."""
        if not self.verify_key:
            return ""
        reason = ""
        for attempt in range(3):  # the speech-to-text sometimes stops early on a good take: a word-count doubt is listened to again before it counts
            heard = self._listen(wav)
            if heard is None:
                return ""
            reason = judge_take(heard[0], heard[1], block.text, self.language)
            if not reason or (attempt == 1 and "words" not in reason):
                break
        return reason

    def _record(self, block: VoiceBlock, directory: Path) -> dict:
        """Create (or reuse) block_NNN.wav and block_NNN.json at natural speed. A take is kept only after it was listened to and is the right language and text."""
        directory.mkdir(parents=True, exist_ok=True)
        wav = directory / f"block_{block.index:03d}.wav"
        meta = directory / f"block_{block.index:03d}.json"
        if wav.is_file() and meta.is_file():
            cached = json.loads(meta.read_text(encoding="utf-8"))
            if cached.get("key") == block.key and cached.get("engine") == self.engine and cached.get("voice") == self._voice_name(block):
                if cached.get("voice_cleanup") != CLEANUP:  # a take made before the outro cleaner: clean it once, in place (no new voice call)
                    try:
                        trimmed = clean_voice_ending(wav)
                    except (EOFError, wave.Error, OSError):  # not a readable take: leave it to the usual checks
                        trimmed = False
                    if trimmed:
                        cached["duration"] = self.duration(wav)
                        for word in cached.get("words", []):
                            word["end"] = min(word["end"], cached["duration"])
                            word["start"] = min(word["start"], word["end"])
                        for stale in directory.glob(f"block_{block.index:03d}.x*.wav"):  # the paced copies are made again from the clean take
                            stale.unlink(missing_ok=True)
                    cached["voice_cleanup"] = CLEANUP
                    meta.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
                if cached.get("verified") or not self.verify_key or not self._verify(wav, block):  # a take from before the check existed is checked once
                    if self.verify_key and not cached.get("verified"):
                        cached["verified"] = True
                        meta.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
                    return {"wav": wav, **cached}
        reason = ""
        for attempt in range(MAX_TAKES):
            result = self._take(block, directory, wav, meta, plain=attempt == MAX_TAKES - 1)  # a retry keeps the emotion direction; only the last try is the plain text
            reason = self._verify(wav, block)
            if not reason:
                if self.verify_key:
                    result["verified"] = True
                    meta.write_text(json.dumps({k: v for k, v in result.items() if k != "wav"}, ensure_ascii=False), encoding="utf-8")
                return result
            wav.unlink(missing_ok=True)
            meta.unlink(missing_ok=True)  # a wrong take is never kept
        raise RuntimeError(f"Voice part {block.index} was recorded {MAX_TAKES} times and no take was right ({reason}). Nothing else is lost: press Try again, or redo that part later.")

    def _take(self, block: VoiceBlock, directory: Path, wav: Path, meta: Path, plain: bool = False) -> dict:
        """Record one take of a block (no cache): block_NNN.wav and block_NNN.json are written."""
        raw = directory / f"block_{block.index:03d}.raw"
        gender = self.genders.get(block.speaker, "male")
        script_words = _words(block.text)
        heard: list[dict]
        engine = self.engine
        pcm = b""
        rate = 24000
        if engine == "gemini":
            if time.monotonic() < self._gemini_pause:
                engine = "edge"
            else:
                try:
                    pcm, rate = self._gemini_pcm(block.text, self.voices.get(block.speaker, "Algenib"), block.delivery, self.profiles.get(block.speaker, ""), plain=plain)
                except RuntimeError as exc:
                    if "GEMINI_API_KEY is empty" in str(exc):
                        raise
                    if not self.allow_edge_fallback:
                        raise VoicePaused(str(exc)) from exc
                    self._gemini_pause = time.monotonic() + 600  # Gemini voice is overloaded or out of quota: edge-tts speaks the next lines for a while
                    engine = "edge"
        if engine == "edge":
            heard = self._edge_audio(block.text, gender, raw)
            self._polish(raw, wav)
            raw.unlink(missing_ok=True)
        else:
            with wave.open(str(raw), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(rate)
                handle.writeframes(pcm)
            self._polish(raw, wav)
            raw.unlink(missing_ok=True)
            heard = self._transcribe_words(wav)
        duration = self.duration(wav)
        words = align_words(script_words, heard, duration) if heard else align_in_speech(script_words, speech_segments(wav), duration)
        voice = self._voice_name(block) if engine == self.engine else gender  # a fallback take is stored as edge-tts, so a later Retry can redo it with Gemini
        result = {
            "key": block.key, "engine": engine, "voice": voice,
            "model": self.last_model if engine == "gemini" else "edge-tts",
            "voice_cleanup": CLEANUP, "duration": duration, "words": words,
        }
        meta.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return {"wav": wav, **result}


def assemble_voice_track(blocks: list[VoiceBlock], results: list[dict], destination: Path, *, lead: float = 0.35, tail: float = 0.9) -> dict:
    """Join block audio with pauses. Returns the timeline: per-beat start/end and per-word times on the global clock."""
    frames = bytearray()

    def silence(seconds: float) -> None:
        frames.extend(b"\x00\x00" * round(seconds * SAMPLE_RATE))

    silence(lead)
    beat_words: dict[int, list[dict]] = {}
    beat_start: dict[int, float] = {}
    for block, result in zip(blocks, results):
        if block.index > 1:
            silence(max(0.18, block.pause_before))
        offset = len(frames) / 2 / SAMPLE_RATE
        with wave.open(str(result["wav"]), "rb") as handle:
            frames.extend(handle.readframes(handle.getnframes()))
        words = [{**word, "start": word["start"] + offset, "end": word["end"] + offset} for word in result["words"]]
        cursor = 0
        for beat_number, text in zip(block.beats, block.texts):
            count = len(_words(text))
            chosen = words[cursor:cursor + count]
            cursor += count
            beat_words.setdefault(beat_number, []).extend(chosen)  # a line spoken by two voices (narrator and a character) is in two blocks
            beat_start[beat_number] = min(beat_start.get(beat_number, 1e9), chosen[0]["start"] if chosen else offset)
        beat_start[block.beats[0]] = min(beat_start[block.beats[0]], offset)
    silence(tail)
    total = len(frames) / 2 / SAMPLE_RATE
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(bytes(frames))
    order = sorted(beat_start)
    beats = {}
    for position, number in enumerate(order):
        start = 0.0 if position == 0 else beat_start[number]
        end = beat_start[order[position + 1]] if position + 1 < len(order) else total
        beats[number] = {"start": round(start, 3), "end": round(end, 3), "words": beat_words.get(number, [])}
    return {"total": round(total, 3), "beats": beats}
