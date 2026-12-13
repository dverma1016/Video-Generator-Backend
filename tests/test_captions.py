import json

from app.services import llm
from app.services.captions import Providers, build_captions, romanize
from app.services.story_agent import StoryAgent
from app.services.video_editor import Shot, VideoEditor


def _fake_gemini(answers: dict[int, list[str]], calls: list):
    def respond(self, system, user, schema, *, temperature, timeout):
        sent = json.loads(user)["beats"]
        calls.append([beat["beat_number"] for beat in sent])
        return json.dumps({"beats": [{"beat_number": number, "words": words} for number, words in answers.items() if number in calls[-1]]})

    return respond


GEMINI = Providers(gemini_key="key")
BEATS = {1: ("यह बहुत अजीब है", ["यह", "बहुत", "अजीब", "है"]), 2: ("डॉक्टर साहब", ["डॉक्टर", "साहब"])}


def test_gemini_spellings_are_used_when_they_are_valid(monkeypatch):
    calls: list = []
    monkeypatch.setattr(StoryAgent, "_gemini_json", _fake_gemini({1: ["ye", "bahut", "ajeeb", "hai"], 2: ["doctor", "saahab"]}, calls))
    assert romanize(BEATS, GEMINI) == {1: ["ye", "bahut", "ajeeb", "hai"], 2: ["doctor", "saahab"]}


def test_a_beat_with_the_wrong_word_count_or_leftover_hindi_is_left_out(monkeypatch):
    calls: list = []
    monkeypatch.setattr(StoryAgent, "_gemini_json", _fake_gemini({1: ["ye", "bahut ajeeb", "hai"], 2: ["doctor", "साहब"]}, calls))
    assert romanize(BEATS, GEMINI) == {}


def test_captions_are_cached_per_beat_and_only_changed_beats_are_asked_again(monkeypatch, tmp_path):
    calls: list = []
    monkeypatch.setattr(StoryAgent, "_gemini_json", _fake_gemini({1: ["ye", "bahut", "ajeeb", "hai"], 2: ["doctor", "saahab"]}, calls))
    first = build_captions(tmp_path, BEATS, GEMINI)
    assert first[1][2] == "ajeeb" and calls == [[1, 2]]
    build_captions(tmp_path, BEATS, GEMINI)
    assert calls == [[1, 2]]  # nothing changed, nothing asked
    edited = {**BEATS, 2: ("डॉक्टर जी", ["डॉक्टर", "जी"])}
    monkeypatch.setattr(StoryAgent, "_gemini_json", _fake_gemini({2: ["doctor", "ji"]}, calls))
    again = build_captions(tmp_path, edited, GEMINI)
    assert calls[-1] == [2] and again[2] == ["doctor", "ji"] and again[1][1] == "bahut"


def test_a_beat_gemini_keeps_getting_wrong_falls_back_without_failing(monkeypatch, tmp_path):
    calls: list = []
    monkeypatch.setattr(StoryAgent, "_gemini_json", _fake_gemini({1: ["ye", "bahut", "ajeeb", "hai"], 2: ["only-one"]}, calls))
    result = build_captions(tmp_path, BEATS, GEMINI)
    assert 1 in result and 2 not in result
    assert len(calls) == 2 and calls[1] == [2]  # one retry for the bad beat, then the rules take over


def test_portrait_graphics_keep_the_title_without_narration_subtitles(tmp_path):
    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    words = [{"text": "अजीब", "start": 0.0, "end": 0.4, "roman": "ajeeb"}, {"text": "बात", "start": 0.4, "end": 0.8}]
    ass = tmp_path / "captions.ass"
    editor.write_graphics("Title Here", "", [Shot(number=1, image=tmp_path / "x.png", start=0.0, duration=1.0, words=words)], ass, 720, 1280)
    text = ass.read_text(encoding="utf-8-sig")
    assert "Title Here" in text and text.count("Dialogue:") == 1
    assert "Style: Caption" not in text and "ajeeb" not in text.lower() and "बात" not in text


def _fake_openai(answers, calls):
    def respond(key, model, system, user):
        calls.append(("openai", model))
        return json.dumps({"beats": [{"beat_number": n, "words": w} for n, w in answers.items()]})

    return respond


def test_openai_is_asked_first_and_gemini_is_not_needed(monkeypatch):
    calls: list = []
    monkeypatch.setattr(llm, "openai_json", _fake_openai({1: ["ye", "bahut", "ajeeb", "hai"], 2: ["doctor", "saahab"]}, calls))

    def gemini_must_not_run(self, *args, **kwargs):
        raise AssertionError("Gemini should not be called when OpenAI answered")

    monkeypatch.setattr(StoryAgent, "_gemini_json", gemini_must_not_run)
    both = Providers(openai_key="o", openai_model="m", gemini_key="g")
    assert romanize(BEATS, both)[1][2] == "ajeeb" and calls == [("openai", "m")]


def test_gemini_takes_over_when_openai_fails(monkeypatch):
    def openai_down(key, model, system, user):
        raise RuntimeError("503")

    gemini_calls: list = []
    monkeypatch.setattr(llm, "openai_json", openai_down)
    monkeypatch.setattr(StoryAgent, "_gemini_json", _fake_gemini({1: ["ye", "bahut", "ajeeb", "hai"], 2: ["doctor", "saahab"]}, gemini_calls))
    assert romanize(BEATS, Providers(openai_key="o", gemini_key="g"))[2] == ["doctor", "saahab"]


def test_without_any_key_or_when_everyone_fails_it_raises_so_the_rules_take_over(monkeypatch):
    import pytest

    with pytest.raises(RuntimeError):
        romanize(BEATS, Providers())

    def down(*args, **kwargs):
        raise RuntimeError("503")

    monkeypatch.setattr(llm, "openai_json", down)
    with pytest.raises(RuntimeError):
        romanize(BEATS, Providers(openai_key="o"))
