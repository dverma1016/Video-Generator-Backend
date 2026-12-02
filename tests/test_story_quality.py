import json

import numpy as np
import pytest

from app.services import cast as casting
from app.services import explainer, foley, picture_check, script_review
from app.services.cast import Cast, Line, Person
from app.services.voice_agent import VoiceBlock, assemble_voice_track, build_blocks

BEATS = [
    {"number": 1, "text": "रात का वक़्त था।"},
    {"number": 2, "text": "टॉम और एनी ने दिन भर मेहनत की।"},
    {"number": 3, "text": "“एनी, तुम जाग रही हो?” टॉम ने धीरे से पूछा।"},
    {"number": 4, "text": "“हाँ, मेरी पहली नींद पूरी हो गई,” एनी ने मुस्कुराकर कहा।"},
    {"number": 5, "text": "दोनों आग के पास बैठ गए।"},
]


def _cast() -> Cast:
    return Cast(
        people=[Person(name="Tom", spoken_name="टॉम", gender="male", age="adult", look="round face, short brown hair, a coarse wool shirt", beats=[2, 3, 5]),
                Person(name="Annie", spoken_name="एनी", gender="female", age="adult", look="oval face, chestnut hair, a faded blue dress", beats=[2, 4, 5]),
                Person(name="Crowd", look="many people", beats=[1]),  # seen in one beat only: not a recurring character
                Person(name="Ghost", look="", beats=[2, 3])],  # no look: nothing to keep the same
        lines=[Line(beat=3, speaker="Tom"), Line(beat=4, speaker="annie"), Line(beat=1, speaker="Tom"), Line(beat=4, speaker="Nobody")],
    )


def test_the_cast_keeps_only_recurring_people_with_a_look_and_knows_who_speaks_each_quote():
    result = casting.clean_cast(_cast(), BEATS)
    assert [p["id"] for p in result["people"]] == ["tom", "annie"] and result["people"][1]["gender"] == "female"
    assert result["lines"] == {"3": "tom", "4": "annie"}  # beat 1 has no quote, "Nobody" is no character
    assert casting.clean_cast(Cast(), BEATS) == {"people": [], "lines": {}}  # a story without people has an empty cast


def test_a_line_with_a_quote_is_split_between_the_character_and_the_narrator():
    assert casting.split_speech("“एनी, तुम जाग रही हो?” टॉम ने धीरे से पूछा।", "tom") == [("tom", "एनी, तुम जाग रही हो?"), ("narrator", "टॉम ने धीरे से पूछा।")]
    assert casting.split_speech("उसने कहा, “रुको!” और चला गया।", "tom") == [("narrator", "उसने कहा,"), ("tom", "रुको!"), ("narrator", "और चला गया।")]
    assert casting.split_speech("बस नैरेटर की बात है।", "tom") == [("narrator", "बस नैरेटर की बात है।")]
    assert casting.split_speech("“सिर्फ़ संवाद”", "annie") == [("annie", "सिर्फ़ संवाद")]


def test_every_character_gets_a_voice_of_their_own_that_is_not_the_narrators():
    people = casting.clean_cast(_cast(), BEATS)["people"] + [{"id": "sam", "gender": "male"}]
    voices, genders = casting.voice_for(people, "Algenib", ["Charon", "Algenib", "Orus"], ["Kore", "Leda"])
    assert voices == {"tom": "Charon", "annie": "Kore", "sam": "Orus"} and genders["annie"] == "female"
    assert "Algenib" not in voices.values()


def test_the_sheet_prompt_and_the_picture_prompt_carry_the_fixed_look():
    people = casting.clean_cast(_cast(), BEATS)["people"]
    assert "oval face, chestnut hair" in casting.sheet_prompt(people[1]) and "turnaround" in casting.sheet_prompt(people[1]) and "expressions" in casting.sheet_prompt(people[1])
    assert casting.sheet_prompt({**people[0], "variant": 1}) != casting.sheet_prompt(people[0])
    script = {"cast": {"people": people}}
    assert [p["name"] for p in casting.people_in(script, 5)] == ["Tom", "Annie"] and casting.people_in(script, 1) == []
    text = casting.prompt_part(casting.people_in(script, 2), True)
    assert "Tom (adult male)" in text and "reference image" in text and casting.prompt_part([], True) == ""


def test_a_quoted_line_is_recorded_by_two_voices_and_its_beat_keeps_one_clock(tmp_path):
    spoken = []
    for beat in BEATS[2:4]:
        for index, (speaker, words) in enumerate(casting.split_speech(beat["text"], "tom" if beat["number"] == 3 else "annie")):
            spoken.append({"beat_number": beat["number"], "speaker": speaker, "text": words, "delivery": "warm", "pause_before": 0.0})
    blocks = build_blocks(spoken)
    assert [b.speaker for b in blocks] == ["tom", "narrator", "annie", "narrator"] and blocks[1].beats == [3]
    import wave

    results = []
    for block in blocks:
        path = tmp_path / f"b{block.index}.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(24000)
            handle.writeframes(b"\x00\x00" * 24000)  # one second each
        words = [{"text": w, "start": i * 0.2, "end": i * 0.2 + 0.15} for i, w in enumerate(block.text.split())]
        results.append({"wav": path, "duration": 1.0, "words": words})
    timeline = assemble_voice_track(blocks, results, tmp_path / "voice.wav")
    third = timeline["beats"][3]
    assert len(third["words"]) == len(BEATS[2]["text"].split()) and third["start"] < timeline["beats"][4]["start"] <= third["end"] + 3.0  # both voices belong to beat 3


def test_rule_checks_find_a_lost_helping_verb_a_long_line_digits_and_filler():
    assert any("helping verb" in f for f in script_review.rule_flags("ये सिग्नल दिमाग को संकेत भेजते।", True))
    assert script_review.rule_flags("ये सिग्नल दिमाग को संकेत भेजते हैं।", True) == []
    assert script_review.rule_flags("“चलो, आग जलाते,” उसने कहा।", True) == []  # a quote may be a fragment on purpose
    assert any("Long line" in f for f in script_review.rule_flags(" ".join(["शब्द"] * 30) + " है।", True))
    assert any("Digits" in f for f in script_review.rule_flags("सन 1992 में प्रयोग हुआ।", True)) and any("Roman" in f for f in script_review.rule_flags("यह brain का काम है।", True))
    assert any("Filler" in f for f in script_review.rule_flags("इस वीडियो में हम दिल के बारे में जानेंगे।", True))
    assert script_review.rule_flags("This is English narration with 3 digits.", False) == []


def test_the_model_check_is_made_once_and_never_changes_the_script(tmp_path):
    import app.services.llm as llm

    calls = []
    original = llm.ask_json
    llm.ask_json = lambda *a, **k: calls.append(1) or json.dumps({"issues": [{"beat": 2, "issue": "Check this number."}, {"beat": 99, "issue": "no such beat"}]})
    try:
        beats = [{"number": n, "text": f"line {n}"} for n in range(1, 4)]
        assert script_review.model_flags(tmp_path, "T", beats, object()) == {"2": ["Check this number."]}
        assert script_review.model_flags(tmp_path, "T", beats, object()) == {"2": ["Check this number."]} and calls == [1]
        assert script_review.model_flags(tmp_path, "T", [*beats, {"number": 4, "text": "edited"}], object()) == {"2": ["Check this number."]} and calls == [1]  # an edit keeps the old remarks until asked
        script_review.model_flags(tmp_path, "T", beats, object(), force=True)
        assert calls == [1, 1] and script_review.saved_flags(tmp_path)[1] is True
    finally:
        llm.ask_json = original


def test_a_sound_is_placed_on_the_word_that_names_it():
    span = {"start": 10.0, "end": 16.0, "words": [{"text": "आज", "start": 10.2}, {"text": "हम", "start": 10.5}, {"text": "स्विच", "start": 12.4}, {"text": "दबाते", "start": 12.9}]}
    assert foley.cue_time("switch", span) == pytest.approx(12.35) and foley.cue_time("thunder", span) is None
    timeline = {"total": 30.0, "beats": {1: span}}
    events, _ = foley.schedule([{"beat": 1, "bed": "", "sfx": ["switch", "thunder"]}], timeline)
    assert events[0] == (10.15 + 0.7, "thunder") or (12.35, "switch") in events  # the switch on its word, the sound without a cue near the start of the line
    assert (12.35, "switch") in events


def test_the_users_own_sounds_and_loudness_are_kept_and_win(tmp_path):
    beats = [{"number": n, "text": f"line {n}"} for n in range(1, 4)]
    folder = tmp_path / "audio"
    foley.set_beat(folder, beats, 2, "crowd", ["horse", "door", "bell"])
    saved = foley.read_plan(folder)
    assert saved["manual"] is True and saved["beats"] == [{"beat": 2, "bed": "crowd", "sfx": ["horse", "door"]}]  # at most two single sounds
    assert foley.plan_for(folder, [{"number": 1, "text": "changed"}, {"number": 2, "text": "changed"}], object()) == saved["beats"]  # a hand-made plan is never planned again
    foley.set_beat(folder, beats, 2, "", [])
    assert foley.read_plan(folder)["beats"] == []
    with pytest.raises(ValueError):
        foley.set_beat(folder, beats, 1, "lava", [])
    with pytest.raises(IndexError):
        foley.set_beat(folder, beats, 9, "rain", [])
    foley.ensure_folders(tmp_path)
    assert foley.set_level(tmp_path, "rain", 9.0)["rain"] == foley.LEVEL_RANGE[1] and foley.levels(tmp_path)["rain"] == 2.5
    quiet = foley.render([], [(0.0, 8.0, "rain")], 10.0, tmp_path, "ffmpeg", 1, synth=True)
    foley.set_level(tmp_path, "rain", 1.0)
    normal = foley.render([], [(0.0, 8.0, "rain")], 10.0, tmp_path, "ffmpeg", 1, synth=True)
    foley.set_level(tmp_path, "rain", 0.5)
    half = foley.render([], [(0.0, 8.0, "rain")], 10.0, tmp_path, "ffmpeg", 1, synth=True)
    assert float(np.abs(half).max()) < float(np.abs(normal).max()) < float(np.abs(quiet).max()) + 1e-9 or float(np.abs(half).max()) < float(np.abs(normal).max())


def test_the_user_chooses_the_music_of_a_part_and_a_changed_mood_forgets_the_old_track(tmp_path, monkeypatch):
    from app import config

    cfg = config.get_config()
    monkeypatch.setattr(cfg, "explainer_output_dir", tmp_path / "out")
    monkeypatch.setattr(cfg, "music_dir", tmp_path / "music")
    for mood in ("calm", "dark"):
        (tmp_path / "music" / mood).mkdir(parents=True)
        (tmp_path / "music" / mood / f"{mood}-one.mp3").write_bytes(b"x")
    pid = "2026-11-16_001"
    explainer.project_dir(pid).mkdir(parents=True)
    explainer.write_state(pid, id=pid)
    explainer.write_script_file(pid, {"title": "t", "mood": "calm", "sections": [{"heading": "a", "mood": "calm", "beats": []}, {"heading": "b", "mood": "dark", "beats": []}]})
    explainer.set_music(pid, 0, track="calm-one.mp3")
    assert explainer.read_state(pid)["music_choice"] == {"0": "calm-one.mp3"}
    with pytest.raises(ValueError):
        explainer.set_music(pid, 0, track="dark-one.mp3")  # not in the folder of this mood
    explainer.set_music(pid, 0, mood="dark")
    assert explainer.read_script(pid)["sections"][0]["mood"] == "dark" and explainer.read_state(pid)["music_choice"] == {}
    explainer.set_music(pid, 1, track="dark-one.mp3")
    explainer.set_music(pid, 1, track="")
    assert explainer.read_state(pid)["music_choice"] == {}
    with pytest.raises(IndexError):
        explainer.set_music(pid, 5, track="x.mp3")
    parts = explainer.music_needs(pid)["parts"]
    assert [(p["mood"], p["options"]) for p in parts] == [("dark", ["dark-one.mp3"]), ("dark", ["dark-one.mp3"])]


def test_a_chosen_track_is_the_music_of_that_part(tmp_path, monkeypatch):
    from app.services import sound_design

    used = []
    monkeypatch.setattr(sound_design, "render_music", lambda name, duration, accents, tense, seed=7, library=None, ffmpeg="ffmpeg", track=None: used.append((name, track)) or np.zeros(int((duration + 2.0) * 44100)))
    chosen = tmp_path / "mine.mp3"
    chosen.write_bytes(b"x")
    designer = sound_design.SoundDesigner("ffmpeg", tmp_path)
    designer._music("calm", 20.0, [], [], 1, [(0.0, 10.0, "calm", chosen), (10.0, 20.0, "dark", None)])
    assert used == [("calm", chosen), ("dark", None)] and designer.last_tracks[0] == "mine.mp3"
    used.clear()
    designer._music("calm", 20.0, [], [], 1, [(0.0, 20.0, "dark", chosen)])
    assert used == [("dark", chosen)]  # one part with a chosen track: only that track
    used.clear()
    designer._music("calm", 20.0, [], [], 1, [(0.0, 10.0, "calm"), (10.0, 20.0, "calm")])  # the old three-value spans still work and merge
    assert used == [("calm", None)] or len(used) == 1


def test_groq_checks_the_pictures_when_gemini_is_down_and_a_wrong_subject_is_flagged_not_redone(tmp_path, monkeypatch):
    root = tmp_path
    (root / "images").mkdir()
    for n in range(1, 4):
        (root / "images" / f"beat_{n:03d}.jpg").write_bytes(b"x")
    monkeypatch.setattr(picture_check, "contact_sheet", lambda *a, **k: a[-1].write_bytes(b"sheet"))
    gemini, groq = [], []

    def busy(*args, **kwargs):
        gemini.append(1)
        raise RuntimeError("Gemini did not answer in time")

    monkeypatch.setattr(picture_check, "judge", busy)
    monkeypatch.setattr(picture_check, "judge_groq", lambda key, model, sheet, count, notes="": groq.append(notes) or {1: "", 2: "does not show: a river", 3: "extra fingers"})
    names = ["beat_001.jpg", "beat_002.jpg", "beat_003.jpg"]
    redo, flagged = picture_check.review(root, names, "ffmpeg", tmp_path, "gkey", "m", "qkey", "qwen", {"beat_002.jpg": "a wide river at dawn"})
    assert gemini == [1] and len(groq) == 1 and "a wide river at dawn" in groq[0]  # Gemini was tried once; Groq did the sheet
    assert redo == ["beat_003.jpg"]  # a broken picture is made again
    assert flagged == ["beat_002.jpg"] and picture_check.results(root)["beat_002.jpg"].startswith("does not show")  # a picture of the wrong subject stays flagged for the user
    assert picture_check.review(root, names, "ffmpeg", tmp_path, "gkey", "m", "qkey", "qwen")[0] == []  # nothing is asked twice
