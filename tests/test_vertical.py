import json
import wave

import pytest

from app.services import explainer as ex
from app.services import vertical as vt


def _script(sections=4, per=5):
    parts = []
    for s in range(sections):
        beats = [{"text": f"line {s}-{b}", "image_prompt": f"picture {s}-{b}", "bink": "none", "impact": b == 2, "show_label": "key fact" if b == 3 else "", "delivery": "warm"} for b in range(per)]
        parts.append({"heading": f"part {s + 1}", "mood": "calm", "beats": beats})
    return {"title": "T", "title_hindi": "ट", "setting": "a world", "mood": "calm", "sections": parts}


def _timeline(count=20, seconds=6.0):
    beats = {}
    for n in range(1, count + 1):
        start = (n - 1) * seconds + 0.4
        beats[n] = {"start": start - 0.4, "end": start + seconds - 0.4, "words": [{"text": f"w{n}-{i}", "start": start + i * 0.5, "end": start + i * 0.5 + 0.4} for i in range(8)]}
    return {"total": count * seconds + 1, "beats": beats}


def test_a_trailer_keeps_the_final_answer_back_and_always_fits_into_fifty_seconds(monkeypatch):
    import app.services.llm as llm

    script, timeline = _script(), _timeline()
    answer = {"title": "A curious title", "tease": "Poori kahani channel par", "beats": [1, 2, 4, 6, 8, 9, 11, 12, 14, 16, 17, 18, 19, 20, 99]}  # beats 16-20 are the last part; 99 does not exist
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: json.dumps(answer))
    plan = vt.plan_trailer(script, timeline, object())
    last_part = set(range(16, 21))
    assert not set(plan["beats"]) & last_part and 99 not in plan["beats"] and plan["beats"] == sorted(plan["beats"])
    assert vt.seconds_of(timeline, plan["beats"]) <= vt.MAX_SECONDS and len(plan["beats"]) >= vt.MIN_BEATS and plan["beats"][0] == 1
    assert plan["title"] == "A curious title" and plan["tease"] == "Poori kahani channel par"


def test_a_model_that_answers_badly_is_replaced_by_the_rules(monkeypatch):
    import app.services.llm as llm

    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: "not json")
    script, timeline = _script(), _timeline()
    plan = vt.plan_trailer(script, timeline, object())
    assert plan["beats"][:2] == [1, 2] and len(plan["beats"]) >= vt.MIN_BEATS and not set(plan["beats"]) & set(range(16, 21))
    assert vt.seconds_of(timeline, plan["beats"]) <= vt.MAX_SECONDS and plan["title"] == "ट"


def test_a_part_takes_the_lines_of_one_section_up_to_fifty_seconds():
    script, timeline = _script(per=12), _timeline(count=48, seconds=6.0)
    plan = vt.plan_part(script, timeline, 1)
    assert plan["title"] == "part 2" and plan["beats"][0] == 13 and vt.MIN_BEATS <= len(plan["beats"]) <= 12
    assert vt.seconds_of(timeline, plan["beats"]) <= vt.MAX_SECONDS + 6.0
    with pytest.raises(IndexError):
        vt.plan_part(script, timeline, 9)


def test_the_voice_is_cut_line_by_line_and_the_words_move_to_the_new_clock(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_output_dir", tmp_path)
    pid = "2026-11-17_001"
    (ex.project_dir(pid) / "audio").mkdir(parents=True)
    timeline = _timeline(count=6)
    rate = 24000
    with wave.open(str(ex.project_dir(pid) / "audio" / "voice.wav"), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x01\x00" * int(timeline["total"] * rate))
    new, speech = vt.cut_voice(pid, [2, 5], timeline, tmp_path / "cut.wav")
    first, second = new["beats"][2], new["beats"][5]
    assert first["start"] == pytest.approx(vt.LEAD) and first["words"][0]["start"] == pytest.approx(vt.LEAD + 0.06, abs=0.01) and "roman" not in first["words"][0]
    assert second["start"] == pytest.approx(first["end"] + vt.GAP) and "roman" not in second["words"][0]
    assert speech == pytest.approx(second["end"]) and new["total"] == pytest.approx(speech + 0.5 + vt.END_CARD_SECONDS, abs=0.01)
    with wave.open(str(tmp_path / "cut.wav"), "rb") as handle:
        assert handle.getnframes() / handle.getframerate() == pytest.approx(new["total"], abs=0.01)


def test_the_tall_shots_follow_the_speech_and_the_end_card_words_name_the_full_video():
    short = {"id": "s001", "beats": [2, 5]}
    script = _script()
    new = {"total": 20.0, "beats": {2: {"start": 0.3, "end": 6.3, "words": [{"text": "a", "start": 0.4, "end": 0.8}, {"text": "b", "start": 4.0, "end": 4.4}]}, 5: {"start": 6.44, "end": 11.0, "words": []}}}
    shots = vt.make_shots(short, "2026-11-17_009", new, script)
    assert shots[0].start == 0.0 and shots[0].duration >= 3.0 and sum(1 for s in shots if s.beat == 2) == 2 and shots[1].zoom != shots[0].zoom
    assert shots[-1].start + shots[-1].duration == pytest.approx(11.0, abs=0.01) and [w["text"] for w in shots[0].words] == ["a"]
    assert vt.card_lines("Poori kahani channel par") == ["POORI KAHANI?", "POORA VIDEO", "CHANNEL PAR"] and vt.card_lines("Kya sach hai") == ["KYA SACH HAI", "POORA VIDEO", "CHANNEL PAR"]


def test_the_publishing_text_links_to_the_long_video_when_it_is_up(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_output_dir", tmp_path)
    pid = "2026-11-17_001"
    ex.project_dir(pid).mkdir(parents=True)
    ex.write_state(pid, id=pid)
    short = {"title": "Raat ke 2 baje aankh khulna", "tease": "Poori kahani channel par"}
    before = vt.default_publish(pid, short, _script())
    assert before["title"].endswith("#Shorts") and "link lagayiye" in before["description"] and before["tags"][0] == "shorts"
    ex.write_state(pid, youtube={"id": "abc", "url": "https://www.youtube.com/watch?v=abc"})
    assert "https://www.youtube.com/watch?v=abc" in vt.default_publish(pid, short, _script())["description"]


def test_a_short_stops_for_the_approval_of_its_pictures_and_a_new_picture_asks_again(tmp_path, monkeypatch):
    from app import config

    cfg = config.get_config()
    monkeypatch.setattr(cfg, "explainer_output_dir", tmp_path)
    pid = "2026-11-17_001"
    (ex.project_dir(pid) / "audio").mkdir(parents=True)
    (ex.project_dir(pid) / "audio" / "voice.wav").write_bytes(b"x")
    (ex.project_dir(pid) / "audio" / "timeline.json").write_text(json.dumps({"total": 130, "beats": {str(k): v for k, v in _timeline()["beats"].items()}}), encoding="utf-8")
    ex.write_state(pid, id=pid)
    ex.write_script_file(pid, _script())
    started = []
    monkeypatch.setattr(vt, "start", lambda project, short: started.append(short) or True)
    monkeypatch.setattr(vt, "plan_trailer", lambda *a, **k: {"title": "Title", "tease": "Poori kahani channel par", "beats": [1, 2, 4, 6]})
    short = vt.create(pid, "trailer")
    assert short["id"] == "s001" and started == ["s001"] and short["status"] == "queued"
    with pytest.raises(ValueError):
        vt.create(pid, "part")  # a part needs its section

    def draw(project, short_id, script):
        for n in vt.read_short(project, short_id)["beats"]:
            vt.image_file(project, short_id, n).parent.mkdir(parents=True, exist_ok=True)
            vt.image_file(project, short_id, n).write_bytes(b"jpg")

    rendered = []
    monkeypatch.setattr(vt, "stage_images", draw)
    monkeypatch.setattr(vt, "render", lambda *a, **k: rendered.append(1))
    vt.write_short(pid, "s001", auto_approve=True)  # a saved bypass from an older version
    vt.run(pid, "s001")
    state = vt.read_short(pid, "s001")
    assert state["status"] == "awaiting_approval" and state["gate"] == "images" and not state["auto_approve"] and rendered == []
    vt.new_picture(pid, "s001", 4)
    assert vt.read_short(pid, "s001")["variants"] == {"4": 1} and not vt.image_file(pid, "s001", 4).is_file() and started[-1] == "s001"
    vt.run(pid, "s001")
    vt.approve(pid, "s001")
    vt.run(pid, "s001")
    assert rendered == [1] and vt.read_short(pid, "s001")["status"] == "completed"
    assert [item["id"] for item in vt.list_shorts(pid)] == ["s001"]


def test_a_used_up_picture_limit_pauses_the_short_and_a_missing_voice_is_explained(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_output_dir", tmp_path)
    pid = "2026-11-17_002"
    ex.project_dir(pid).mkdir(parents=True)
    ex.write_state(pid, id=pid)
    ex.write_script_file(pid, _script())
    with pytest.raises(ValueError, match="voice"):
        vt.create(pid, "trailer")
    vt.short_dir(pid, "s001").mkdir(parents=True)
    vt.write_short(pid, "s001", id="s001", beats=[1, 2], approved=False, variants={}, status="queued")

    def limit(project, short_id, script):
        raise vt.Paused("limit used up", ex.next_midnight_utc())

    (ex.project_dir(pid) / "audio").mkdir()
    (ex.project_dir(pid) / "audio" / "timeline.json").write_text(json.dumps({"total": 20, "beats": {str(k): v for k, v in _timeline(3)["beats"].items()}}), encoding="utf-8")
    monkeypatch.setattr(vt, "stage_images", limit)
    vt.run(pid, "s001")
    state = vt.read_short(pid, "s001")
    assert state["status"] == "paused" and state["resume_after"]
