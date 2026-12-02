from types import SimpleNamespace

from app.services import editing_director


def sample():
    beats = [
        {"number": 1, "text": "Why did this happen?", "delivery": "curious", "impact": False, "section": 1},
        {"number": 2, "text": "This changed everything.", "delivery": "shocked and intense", "impact": True, "section": 1},
        {"number": 3, "text": "The final answer was quiet.", "delivery": "soft whisper", "impact": False, "section": 2},
    ]
    timeline = {"beats": {1: {"start": 0, "end": 3}, 2: {"start": 3, "end": 6}, 3: {"start": 6, "end": 10}}}
    return beats, timeline


def test_director_uses_meaning_and_delivery_for_motion():
    beats, timeline = sample()
    plan = editing_director.create(beats, timeline)
    assert plan["decisions"][0]["motion"] == "pull_out"
    assert plan["decisions"][1]["motion"] == "impact"
    assert plan["decisions"][1]["transition"] == "flash"
    assert plan["decisions"][2]["motion"] == "push_in"
    assert plan["summary"]["impact_moments"] == 1


def test_creator_override_survives_plan_refresh(tmp_path):
    beats, timeline = sample()
    editing_director.load_or_create(tmp_path, beats, timeline)
    edited = editing_director.update(tmp_path, 1, {"motion": "hold", "grade": "noir", "intensity": .2})
    refreshed = editing_director.load_or_create(tmp_path, beats, timeline)
    first = refreshed["decisions"][0]
    assert first["custom"] is True
    assert (first["motion"], first["grade"], first["intensity"]) == ("hold", "noir", .2)
    assert edited["generated"] is False


def test_plan_is_applied_to_shots_with_stable_cache_key():
    beats, timeline = sample()
    plan = editing_director.create(beats, timeline)
    shots = [SimpleNamespace(beat=1), SimpleNamespace(beat=1), SimpleNamespace(beat=2)]
    editing_director.apply(shots, plan)
    assert shots[0].motion == "pull_out"
    assert shots[1].transition == "cut"
    assert shots[2].grade == "vivid"
    assert len(shots[2].render_key) == 8
