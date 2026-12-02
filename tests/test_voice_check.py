import json

import pytest

from app.services import voice_agent
from app.services.voice_agent import VoiceBlock, VoiceStudio, judge_take

HINDI = "ये किरदार हमने गढ़े हैं पर इनकी हर बात असली रिसर्च पर टिकी है टॉम और एनी ने दिन भर खेत में मेहनत की"


def block(text: str = HINDI) -> VoiceBlock:
    return VoiceBlock(index=7, speaker="narrator", pause_before=0.0, deliveries=["calm"], beats=[1], texts=[text])


def studio(language: str = "hi", key: str = "groq") -> VoiceStudio:
    return VoiceStudio(engine="gemini", ffmpeg="ffmpeg", ffprobe="ffprobe", gemini_key="k", gemini_model="m", openai_key="", voices={}, genders={}, language=language, verify_key=key)


def test_a_take_in_the_wrong_language_or_with_the_wrong_words_is_refused():
    assert judge_take(HINDI, "Hindi", HINDI, "hi") == ""
    assert judge_take(HINDI, "Urdu", HINDI, "hi") == ""  # speech-to-text often calls Hindi Urdu: the letters decide
    assert "English" in judge_take("this is only a testing audio for the voice part number seven", "English", HINDI, "hi")
    assert "English" in judge_take("this is only a testing audio for the voice part number seven", "", HINDI, "hi")
    assert "Hindi" in judge_take(HINDI, "Hindi", "the story of a quiet night in a small village", "en")
    assert "words" in judge_take("ये किरदार", "Hindi", HINDI, "hi")  # a take that stops early
    assert "words" in judge_take(HINDI + " " + HINDI + " " + HINDI, "Hindi", HINDI, "hi")  # a doubled take
    assert judge_take("", "", HINDI, "hi")


def fake_takes(monkeypatch, tmp_path, heard: list, base: int = 0):
    """The studio records takes (faked) and listens to them (faked: one answer per take, the same one every time that take is listened to)."""
    made = []

    def take(self, blk, directory, wav, meta, plain=False):
        wav.write_bytes(b"wav")
        result = {"key": blk.key, "engine": "gemini", "voice": "Algenib", "model": "m", "duration": 20.0, "words": []}
        meta.write_text(json.dumps(result), encoding="utf-8")
        made.append(plain)
        return {"wav": wav, **result}

    monkeypatch.setattr(VoiceStudio, "_take", take)
    monkeypatch.setattr(VoiceStudio, "_listen", lambda self, wav: heard[min(max(0, len(made) - 1 + base), len(heard) - 1)])
    return made


def test_a_wrong_take_is_recorded_again_with_its_emotion_and_never_kept(monkeypatch, tmp_path):
    made = fake_takes(monkeypatch, tmp_path, [("this is a testing audio", "English"), (HINDI, "Hindi")])
    result = studio()._record(block(), tmp_path)
    assert made == [False, False] and result["verified"] is True  # the second take keeps the emotion direction
    assert json.loads((tmp_path / "block_007.json").read_text(encoding="utf-8"))["verified"] is True


def test_only_the_last_try_is_recorded_with_the_plain_text(monkeypatch, tmp_path):
    english = ("this is a testing audio", "English")
    made = fake_takes(monkeypatch, tmp_path, [english, english, (HINDI, "Hindi")])
    result = studio()._record(block(), tmp_path)
    assert made == [False, False, True] and result["verified"] is True
    assert json.loads((tmp_path / "block_007.json").read_text(encoding="utf-8"))["verified"] is True


def test_when_every_take_is_wrong_the_part_stops_with_a_clear_message(monkeypatch, tmp_path):
    fake_takes(monkeypatch, tmp_path, [("testing testing one two three four five", "English")] * voice_agent.MAX_TAKES)
    with pytest.raises(RuntimeError, match="Voice part 7"):
        studio()._record(block(), tmp_path)
    assert not (tmp_path / "block_007.wav").exists() and not (tmp_path / "block_007.json").exists()  # nothing wrong is left behind


def test_an_old_take_that_was_never_checked_is_checked_once_and_replaced_when_wrong(monkeypatch, tmp_path):
    blk = block()
    (tmp_path / "block_007.wav").write_bytes(b"old")
    (tmp_path / "block_007.json").write_text(json.dumps({"key": blk.key, "engine": "gemini", "voice": "Algenib", "model": "m", "duration": 20.0, "words": []}), encoding="utf-8")
    made = fake_takes(monkeypatch, tmp_path, [("this is a testing audio for the voice part", "English"), (HINDI, "Hindi")], base=1)
    studio()._record(blk, tmp_path)
    assert made == [False]  # the old English take was thrown away and recorded again


def test_without_a_check_key_or_when_the_check_is_unavailable_the_take_is_kept(monkeypatch, tmp_path):
    made = fake_takes(monkeypatch, tmp_path, [])
    (tmp_path / "second").mkdir()
    assert studio(key="")._record(block(), tmp_path)["engine"] == "gemini" and made == [False]
    made.clear()
    monkeypatch.setattr(VoiceStudio, "_listen", lambda self, wav: None)  # Groq could not be reached
    assert studio()._record(block(), tmp_path / "second")["engine"] == "gemini" and made == [False]


def test_a_word_count_doubt_is_listened_to_again_but_a_wrong_language_is_not_given_many_chances(monkeypatch, tmp_path):
    fake_takes(monkeypatch, tmp_path, [])
    heard = iter([("ये किरदार", "Hindi"), ("ये किरदार", "Hindi"), (HINDI, "Hindi")])  # the speech-to-text stops early twice, then hears everything
    monkeypatch.setattr(VoiceStudio, "_listen", lambda self, wav: next(heard))
    assert studio()._verify(tmp_path / "x.wav", block()) == ""
    calls = []
    monkeypatch.setattr(VoiceStudio, "_listen", lambda self, wav: calls.append(1) or ("a testing audio of the voice part", "English"))
    assert "English" in studio()._verify(tmp_path / "x.wav", block()) and len(calls) == 2
