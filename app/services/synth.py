"""A small numpy synthesizer: instruments, drums and sound effects used to build the sound bed.

Everything returns float arrays at SR samples per second, mono, roughly within -1..1. The sounds are deliberately dark and
soft: real story-reel mixes keep almost all of their energy below 1 kHz so the voice stays in front.
"""
import numpy as np

SR = 44100
TWO_PI = 2.0 * np.pi


def midi(note):
    """MIDI note number(s) to frequency in Hz."""
    return 440.0 * 2.0 ** ((np.asarray(note, dtype=float) - 69.0) / 12.0)


def _t(n: int) -> np.ndarray:
    return np.arange(n) / SR


def _next_pow2(n: int) -> int:
    return 1 << max(1, (n - 1).bit_length())


def lowpass(x: np.ndarray, cutoff: float, order: int = 4) -> np.ndarray:
    """Zero-phase low-pass with a smooth roll-off, done in the frequency domain."""
    n = len(x)
    size = _next_pow2(n)
    spec = np.fft.rfft(x, size)
    spec *= 1.0 / (1.0 + (np.fft.rfftfreq(size, 1 / SR) / cutoff) ** (2 * order))
    return np.fft.irfft(spec, size)[:n]


def highpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    return x - lowpass(x, cutoff, order)


def bandpass(x: np.ndarray, low: float, high: float) -> np.ndarray:
    return lowpass(highpass(x, low), high)


def fade(x: np.ndarray, attack: float = 0.0, release: float = 0.0) -> np.ndarray:
    out = x.copy()
    a, r = min(int(attack * SR), len(x)), min(int(release * SR), len(x))
    if a > 0:
        out[:a] *= np.linspace(0.0, 1.0, a)
    if r > 0:
        out[-r:] *= np.linspace(1.0, 0.0, r)
    return out


def normalise(x: np.ndarray, peak: float = 1.0) -> np.ndarray:
    top = float(np.max(np.abs(x))) or 1.0
    return x * (peak / top)


def place(track: np.ndarray, sound: np.ndarray, at: float, gain: float = 1.0) -> None:
    """Add `sound` into `track` starting at `at` seconds (clipped to the track)."""
    start = int(round(at * SR))
    if start >= len(track) or start + len(sound) <= 0:
        return
    lo = max(0, -start)
    hi = min(len(sound), len(track) - start)
    track[start + lo:start + hi] += sound[lo:hi] * gain


def reverb(x: np.ndarray, seconds: float, wet: float, rng: np.random.Generator) -> np.ndarray:
    """Room tail: convolve with a dark, exponentially decaying noise impulse response. This is what gives depth."""
    length = int(seconds * SR)
    t = _t(length)
    ir = rng.standard_normal(length) * np.exp(-t * (6.9 / seconds))
    ir = lowpass(ir, 2200, 2)
    ir[: int(0.012 * SR)] *= np.linspace(0, 1, int(0.012 * SR))  # soft pre-delay onset
    ir /= np.sqrt(np.sum(ir ** 2)) or 1.0
    size = _next_pow2(len(x) + length)
    tail = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return (1.0 - wet * 0.5) * x + wet * tail


# ------------------------------------------------------------------ tonal instruments
def strings(freqs, duration: float, rng: np.random.Generator, attack: float, release: float, harmonics: int = 8) -> np.ndarray:
    """A section of bowed strings: detuned sawtooth voices with a slow attack and a gentle vibrato."""
    n = int(duration * SR)
    t = _t(n)
    out = np.zeros(n)
    for f in np.atleast_1d(freqs):
        for detune in (-0.0035, 0.0035):
            vibrato = 1 + 0.0025 * np.sin(TWO_PI * rng.uniform(4.6, 5.4) * t + rng.uniform(0, TWO_PI)) * np.minimum(1.0, t / 1.2)
            phase = np.cumsum(f * (1 + detune) * vibrato) / SR + rng.uniform(0, 1)
            for h in range(1, harmonics + 1):
                out += np.sin(TWO_PI * phase * h) / h
    out /= max(1, len(np.atleast_1d(freqs))) * 2
    return fade(out, attack, release)


def bowed_note(freq: float, duration: float, rng: np.random.Generator) -> np.ndarray:
    """A single legato cello-like note for melodic lines."""
    return strings([freq], duration, rng, attack=min(0.5, duration * 0.3), release=min(0.8, duration * 0.4), harmonics=10)


def sub_bass(freq: float, duration: float, attack: float = 0.4, release: float = 0.8) -> np.ndarray:
    n = int(duration * SR)
    t = _t(n)
    out = np.sin(TWO_PI * freq * t) + 0.3 * np.sin(TWO_PI * 2 * freq * t)
    return fade(out * 0.8, attack, release)


def pluck(freq: float, duration: float = 1.0, bright: float = 1.0) -> np.ndarray:
    """Soft, warm pluck (no bright click) for the playful groove."""
    n = int(duration * SR)
    t = _t(n)
    out = np.zeros(n)
    for h in range(1, 6):
        out += np.sin(TWO_PI * freq * h * t) / h ** 1.3 * np.exp(-(2.6 + h * 1.8 / bright) * t)
    return fade(lowpass(out * 0.7, 2400), 0.004, 0.03)


def chime(freq: float, duration: float = 2.2) -> np.ndarray:
    """Soft bell with inharmonic partials, rolled off so it never gets glassy."""
    n = int(duration * SR)
    t = _t(n)
    out = np.zeros(n)
    for ratio, amp, decay in ((1.0, 1.0, 1.8), (2.756, 0.45, 2.8), (5.404, 0.2, 4.0)):
        out += amp * np.sin(TWO_PI * freq * ratio * t) * np.exp(-decay * t)
    return fade(normalise(lowpass(out, 3200), 0.5), 0.002, 0.08)


# ------------------------------------------------------------------ drums
def kick() -> np.ndarray:
    n = int(0.38 * SR)
    t = _t(n)
    freq = 42 + 95 * np.exp(-t * 26)
    out = np.sin(TWO_PI * np.cumsum(freq) / SR) * np.exp(-t * 8.5) + 0.45 * np.sin(TWO_PI * 160 * t) * np.exp(-t * 30)  # the 160 Hz knock is what phones can play
    return fade(normalise(lowpass(out, 600), 0.9), 0.002, 0.02)


def clap(rng: np.random.Generator, soft: float = 1.0) -> np.ndarray:
    n = int(0.22 * SR)
    t = _t(n)
    noise = bandpass(rng.standard_normal(n), 400, 2800) * np.exp(-t * 24)
    return normalise(noise, 0.7) * soft


def taiko(rng: np.random.Generator) -> np.ndarray:
    n = int(1.1 * SR)
    t = _t(n)
    freq = 38 + 40 * np.exp(-t * 12)
    body = np.sin(TWO_PI * np.cumsum(freq) / SR) * np.exp(-t * 4.2)
    skin = lowpass(rng.standard_normal(n), 700) * np.exp(-t * 18) * 1.4
    return normalise(body + skin, 0.9)


def heartbeat() -> np.ndarray:
    """One lub-dub, felt more than heard."""
    n = int(0.8 * SR)
    out = np.zeros(n)
    for at, level in ((0.0, 1.0), (0.30, 0.6)):
        m = int(0.30 * SR)
        t = _t(m)
        thump = np.sin(TWO_PI * (48 + 18 * np.exp(-t * 28)) * t) * np.exp(-t * 13)
        place(out, thump, at, level)
    return out


# ------------------------------------------------------------------ effects
def swoosh(rng: np.random.Generator, duration: float = 0.7, rising: bool = True, peak: float = 0.5) -> np.ndarray:
    """A low, soft whoosh: noise that glides between two dark bands. It peaks `peak` of the way through (0.5 = in the middle)."""
    n = int(duration * SR)
    noise = rng.standard_normal(n)
    low, high = bandpass(noise, 120, 700), bandpass(noise, 400, 2200)
    ramp = np.linspace(0.0, 1.0, n) ** 1.4
    if not rising:
        ramp = ramp[::-1]
    mix = low * (1 - ramp) + high * ramp
    x = np.linspace(0.0, 1.0, n)
    envelope = np.where(x < peak, np.sin(x / peak * np.pi / 2) ** 2, np.cos((x - peak) / (1 - peak) * np.pi / 2) ** 2)
    return normalise(mix * envelope, 0.9)


def swish(rng: np.random.Generator, duration: float = 0.45) -> np.ndarray:
    """A light, airy swish (like a page turning): high soft noise that sweeps up and fades."""
    n = int(duration * SR)
    x = np.linspace(0.0, 1.0, n)
    noise = lowpass(highpass(rng.standard_normal(n), 1800), 7000)
    envelope = np.sin(np.minimum(1.0, x / 0.4) * np.pi / 2) ** 2 * np.cos(np.clip((x - 0.4) / 0.6, 0, 1) * np.pi / 2) ** 2
    return normalise(noise * envelope, 0.8)


def thump() -> np.ndarray:
    """A soft low knock, felt more than heard."""
    n = int(0.5 * SR)
    t = _t(n)
    out = np.sin(TWO_PI * (55 + 40 * np.exp(-t * 20)) * t) * np.exp(-t * 9)
    return fade(normalise(lowpass(out, 400), 0.8), 0.003, 0.05)


def riser(rng: np.random.Generator, duration: float) -> np.ndarray:
    """Tension build: dark rising noise and a gliding tone that stop right before a hit."""
    n = int(duration * SR)
    t = _t(n)
    progress = t / duration
    noise = bandpass(rng.standard_normal(n), 150, 2000) * progress ** 2.2
    freq = 90 + 420 * progress ** 2
    tone = np.sin(TWO_PI * np.cumsum(freq) / SR) * progress ** 2.6
    return fade(normalise(noise * 0.7 + tone * 0.4, 0.8), 0.15, 0.015)


def boom(rng: np.random.Generator) -> np.ndarray:
    """Cinematic impact: a deep sub drop with a short body thump. No bright click."""
    n = int(1.9 * SR)
    t = _t(n)
    drop = np.sin(TWO_PI * (34 * t + 70 * (1 - np.exp(-6 * t)) / 6)) * np.exp(-2.6 * t)
    thump = lowpass(rng.standard_normal(n), 280) * np.exp(-8 * t) * 0.9
    return normalise(drop + thump, 0.95)


def sting(rng: np.random.Generator) -> np.ndarray:
    """A low, dissonant string swell (a minor second) for horror reveals."""
    n = int(1.9 * SR)
    t = _t(n)
    vibrato = 1 + 0.01 * np.sin(TWO_PI * 5.2 * t)
    out = np.zeros(n)
    for f in (233.1, 246.9, 466.2):
        phase = np.cumsum(f * vibrato) / SR
        for h in range(1, 7):
            out += np.sin(TWO_PI * phase * h) / h
    out *= np.minimum(1.0, t / 0.12) * np.exp(-1.7 * t)
    return fade(normalise(lowpass(out, 1800), 0.9), 0.0, 0.1)


def rimshot(rng: np.random.Generator) -> np.ndarray:
    """Ba-dum-tss, rounded off: kick + clap, a second clap, then a soft cymbal wash."""
    out = np.zeros(int(1.4 * SR))
    place(out, kick(), 0.0, 0.8)
    place(out, clap(rng), 0.0, 0.9)
    place(out, clap(rng, 0.8), 0.15, 0.8)
    wash = lowpass(highpass(rng.standard_normal(int(0.9 * SR)), 2500), 6000) * np.exp(-_t(int(0.9 * SR)) * 5.0)
    place(out, wash, 0.30, 0.45)
    return normalise(out, 0.9)


def air(rng: np.random.Generator, duration: float) -> np.ndarray:
    """Slowly breathing wind / room tone."""
    n = int(duration * SR)
    t = _t(n)
    noise = lowpass(rng.standard_normal(n), 500)
    breathing = 0.55 + 0.45 * np.sin(TWO_PI * 0.07 * t + rng.uniform(0, TWO_PI))
    return normalise(noise * breathing, 0.9)
