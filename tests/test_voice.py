from app.services.voice_agent import MAX_BLOCK_CHARS, align_words, assign_voices, build_blocks


def _beats(rows):
    return [
        {"beat_number": number, "speaker": speaker, "text": f"शब्द {number}", "delivery": delivery, "pause_before": pause}
        for number, (speaker, delivery, pause) in enumerate(rows, start=1)
    ]


def test_blocks_merge_same_speaker_but_split_on_speaker_change_and_reveal_pauses():
    blocks = build_blocks(_beats([
        ("narrator", "calm", 0), ("narrator", "hushed", 0), ("vikram", "calm", 0), ("vikram", "shocked", 0), ("narrator", "calm", 0.7),
    ]))
    assert [block.beats for block in blocks] == [[1, 2], [3, 4], [5]]
    assert blocks[0].delivery == "calm, shifting to hushed"


def test_blocks_respect_the_length_cap():
    long_text = "क" * (MAX_BLOCK_CHARS - 5)
    beats = [{"beat_number": n, "speaker": "narrator", "text": long_text, "delivery": "calm", "pause_before": 0} for n in (1, 2)]
    assert len(build_blocks(beats)) == 2


def test_each_character_gets_a_distinct_voice_by_gender():
    voices = assign_voices(
        [{"character_id": "a", "gender": "male"}, {"character_id": "b", "gender": "female"}, {"character_id": "c", "gender": "male"}], "Algenib",
        ["Charon", "Orus", "Fenrir", "Puck"], ["Kore", "Leda", "Aoede", "Zephyr"],
    )
    assert voices["narrator"] == "Algenib"
    assert len({voices["a"], voices["b"], voices["c"], "Algenib"}) == 4


def test_alignment_fills_words_the_recogniser_misheard():
    script = "एक दिन अचानक उसने खाना छोड़ दिया".split()
    heard = [{"word": w, "start": s, "end": s + 0.3} for w, s in [("एक", 0.0), ("दिन", 0.5), ("अच्छाना", 0.9), ("उसने", 1.4), ("खाना", 1.8), ("छोड़", 2.3), ("दिया", 2.8)]]
    words = align_words(script, heard, 3.4)
    starts = [word["start"] for word in words]
    assert [word["text"] for word in words] == script
    assert starts == sorted(starts)
    assert abs(starts[2] - 0.9) < 0.01


def test_alignment_without_a_recogniser_spreads_words_over_the_audio():
    words = align_words("एक दो तीन चार".split(), [], 4.0)
    assert words[0]["start"] == 0.0
    assert words[-1]["end"] <= 4.0 + 0.01


def test_split_on_mood_gives_every_emotion_its_own_take():
    rows = [("narrator", "calm", 0), ("narrator", "hushed", 0), ("narrator", "hushed", 0), ("narrator", "calm", 0)]
    assert [block.beats for block in build_blocks(_beats(rows))] == [[1, 2, 3, 4]]
    assert [block.beats for block in build_blocks(_beats(rows), split_on_mood=True)] == [[1], [2, 3], [4]]


def test_pace_follows_the_situation():
    from app.services.voice_agent import pace_for

    assert pace_for("hushed and ominous, slowing down", 1.1) < 1.1
    assert pace_for("panicked and breathless, fast", 1.1) > 1.1
    assert pace_for("calm, warm storytelling", 1.1) == 1.1
    assert 0.95 <= pace_for("whisper", 0.9) and pace_for("shouting excited", 1.25) <= 1.25


def test_direction_prompt_names_the_speaker_the_emotion_and_the_lines():
    from app.services.voice_agent import direction_prompt

    prompt = direction_prompt("Kishan, a elderly male character (stern tracker)", "trembling whisper", "साहब, रुकिए!")
    assert "Kishan" in prompt and "trembling whisper" in prompt and prompt.endswith("साहब, रुकिए!")
    assert direction_prompt("", "calm", "नमस्ते").startswith("Perform")


def test_quoted_dialogue_never_asks_gemini_to_switch_voice():
    from app.services.voice_agent import direction_prompt

    prompt = direction_prompt("the narrator", "warm", 'उसने पूछा, “तुम जाग रही हो?”', "Hindi")
    assert "exactly one consistent speaker voice" in prompt
    assert "never imitate, introduce or switch to another speaker" in prompt


def test_direction_prompt_forbids_generated_outro_sounds():
    from app.services.voice_agent import direction_prompt

    prompt = direction_prompt("the narrator", "calm", "Final line")
    assert "speech only" in prompt
    assert "Do not add music" in prompt
    assert "chime" in prompt and "sound effect" in prompt
    assert prompt.endswith("Final line")


def test_whispers_get_a_darker_tone_than_normal_speech():
    from app.services.voice_agent import is_whisper, tone_filter

    assert is_whisper("shocked whisper, slowing down") and is_whisper("hushed and ominous")
    assert not is_whisper("stern, low and measured")
    assert "deesser" in tone_filter(False) and "lowpass" not in tone_filter(False)
    assert "lowpass" in tone_filter(True) and "deesser" in tone_filter(True)


def test_voice_cleanup_removes_isolated_loud_outro_and_fades_to_zero(tmp_path):
    import wave

    import numpy as np

    from app.services.voice_agent import SAMPLE_RATE, clean_voice_ending

    voice = 0.15 * np.sin(2 * np.pi * 220 * np.arange(int(SAMPLE_RATE * 0.5)) / SAMPLE_RATE)
    silence = np.zeros(int(SAMPLE_RATE * 0.1))
    outro = 0.12 * np.sin(2 * np.pi * 120 * np.arange(int(SAMPLE_RATE * 0.2)) / SAMPLE_RATE) + 0.06
    samples = np.concatenate([voice, silence, outro])
    path = tmp_path / "take.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(np.clip(samples * 32768, -32768, 32767).astype(np.int16).tobytes())

    assert clean_voice_ending(path) is True
    with wave.open(str(path), "rb") as handle:
        cleaned = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    assert len(cleaned) < int(SAMPLE_RATE * 0.65)
    assert cleaned[-1] == 0


def test_voice_cleanup_keeps_a_normal_spoken_ending_but_smooths_its_edge(tmp_path):
    import wave

    import numpy as np

    from app.services.voice_agent import SAMPLE_RATE, clean_voice_ending

    samples = 0.15 * np.sin(2 * np.pi * 220 * np.arange(int(SAMPLE_RATE * 0.5)) / SAMPLE_RATE)
    path = tmp_path / "normal.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(np.clip(samples * 32768, -32768, 32767).astype(np.int16).tobytes())

    assert clean_voice_ending(path) is False
    with wave.open(str(path), "rb") as handle:
        cleaned = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    assert len(cleaned) == len(samples)
    assert cleaned[-1] == 0
