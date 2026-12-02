import wave

import numpy as np
import pytest

from app.services import sound_design, synth
from app.services.music import ACCENTS, MOODS, _dip_before, render_music, render_sfx, tension_curve
from app.services.synth import SR
from app.services.voice_agent import is_tense


def _share(signal: np.ndarray, low: float, high: float) -> float:
    spec = np.abs(np.fft.rfft(signal)) ** 2
    freqs = np.fft.rfftfreq(len(signal), 1 / SR)
    return float(spec[(freqs >= low) & (freqs < high)].sum() / spec.sum())


@pytest.mark.parametrize("mood", sorted(MOODS))
def test_every_mood_renders_clean_repeatable_music_that_stays_dark(mood):
    first = render_music(mood, 8.0, [4.0])
    assert np.isfinite(first).all() and np.max(np.abs(first)) <= 0.98
    assert len(first) == int(10.0 * SR)
    assert np.array_equal(first, render_music(mood, 8.0, [4.0]))  # same video, same music
    body = first[: 8 * SR]
    assert 0.03 < float(np.sqrt(np.mean(body ** 2))) < 0.12
    assert _share(body, 4000, SR / 2) < 0.01  # no hiss or glitter on top of the voice
    assert _share(body, 1000, 4000) < 0.08


def test_music_follows_the_story_tension():
    calm = tension_curve(40 * SR, 30.0, [], [])
    built = tension_curve(40 * SR, 30.0, [20.0], [(5.0, 9.0)])
    assert float(calm.max()) <= 0.31
    assert built[int(19.9 * SR)] > 0.95 and built[int(2.0 * SR)] < 0.35  # climbs into the big moment
    assert built[int(7.0 * SR)] > 0.6  # a whispered passage raises it a little
    assert built[int(29.0 * SR)] < built[int(19.9 * SR)]  # and the ending settles


def test_music_drops_out_just_before_a_big_moment_and_returns_after():
    envelope = _dip_before(10 * SR, [5.0])
    assert envelope[int(3.0 * SR)] == 1.0
    assert envelope[int(4.98 * SR)] < 0.2 and envelope[int(4.7 * SR)] < envelope[int(4.5 * SR)]
    assert envelope[int(7.0 * SR)] > 0.95


@pytest.mark.parametrize("accent", [a for a in ACCENTS if a != "none"])
def test_every_accent_adds_a_sound_at_the_moment(accent):
    track = render_sfx("dark", accent, 20.0, [], [10.0])
    assert np.isfinite(track).all()
    assert np.max(np.abs(track[int(10.0 * SR): int(11.0 * SR)])) > 0.05
    assert np.max(np.abs(track[: int(1.0 * SR)])) < 1e-6


def test_effects_are_rare_and_soft():
    assert np.max(np.abs(render_sfx("dark", "none", 20.0, [], [10.0]))) == 0
    cuts = [5.0, 6.0, 7.5, 9.0, 11.0, 13.0, 15.0, 17.0]  # eight picture changes
    track = render_sfx("dark", "none", 20.0, cuts, [])
    busy = [second for second in range(20) if np.max(np.abs(track[second * SR:(second + 1) * SR])) > 0.01]
    assert 1 <= len(busy) <= 4  # a whoosh only on the occasional scene change, not on every cut
    assert np.max(np.abs(track)) < 0.25
    for quiet_mood in ("warm", "light"):
        assert np.max(np.abs(render_sfx(quiet_mood, "none", 20.0, cuts, [])[: 15 * SR])) == 0  # intimate and comic videos get no cut sounds (the last bell comes at the end)
    assert _share(render_sfx("dark", "boom", 20.0, [], [10.0])[: 20 * SR], 4000, SR / 2) < 0.02


def test_tense_cues_come_from_the_delivery_note():
    assert is_tense("hushed and ominous, slowing down")
    assert is_tense("trembling, urgent whisper")
    assert not is_tense("calm, warm storytelling")


def test_your_own_tracks_replace_the_composed_music(tmp_path):
    folder = tmp_path / "dark"
    folder.mkdir()
    t = np.arange(3 * SR) / SR
    tone = (0.3 * np.sin(2 * np.pi * 330 * t) * 32767).astype("<i2")  # a 3 second track, shorter than the video
    with wave.open(str(folder / "mine.wav"), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SR)
        handle.writeframes(tone.tobytes())
    own = render_music("dark", 8.0, [], library=tmp_path)
    assert len(own) == int(10.0 * SR) and np.isfinite(own).all()
    spectrum = np.abs(np.fft.rfft(own[SR * 4: SR * 6]))
    assert abs(np.fft.rfftfreq(2 * SR, 1 / SR)[int(np.argmax(spectrum))] - 330) < 3  # looped and faded, still the same note
    assert not np.array_equal(own, render_music("dark", 8.0, []))  # and not the composed bed


def test_instruments_are_finite_and_in_range():
    rng = np.random.default_rng(3)
    sounds = [synth.kick(), synth.clap(rng), synth.taiko(rng), synth.heartbeat(), synth.swoosh(rng), synth.riser(rng, 2.0),
              synth.boom(rng), synth.sting(rng), synth.rimshot(rng), synth.chime(880), synth.pluck(220), synth.air(rng, 2.0)]
    for sound in sounds:
        assert np.isfinite(sound).all() and 0 < np.max(np.abs(sound)) <= 1.05
    assert _share(synth.swoosh(rng), 3000, SR / 2) < 0.02  # soft whoosh, no hiss


def test_effects_are_lowered_and_duck_under_every_spoken_word(tmp_path, monkeypatch):
    commands = []
    monkeypatch.setattr(sound_design, "_run", lambda command, label: commands.append(command))
    monkeypatch.setattr(sound_design.SoundDesigner, "_music", lambda *args, **kwargs: np.zeros(3 * SR))
    monkeypatch.setattr(sound_design, "render_sfx", lambda *args, **kwargs: np.ones(3 * SR) * 0.5)
    designer = sound_design.SoundDesigner("ffmpeg")
    designer.mix(tmp_path / "voice.wav", tmp_path / "mix.wav", duration=1, cuts=[], accents=[], tense_spans=[],
                 mood="dark", accent="none", work_dir=tmp_path)
    graph = commands[0][commands[0].index("-filter_complex") + 1]
    assert "asplit=3" in graph and "volume=0.42" in graph
    assert "[effects_raw][effects_key]sidechaincompress=threshold=0.02:ratio=8" in graph
