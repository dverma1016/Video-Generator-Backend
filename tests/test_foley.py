import json

import numpy as np
import pytest

from app.services import foley
from app.services.synth import SR


def test_every_sound_the_studio_makes_is_clean_and_the_right_size():
    rng = np.random.default_rng(3)
    for name in foley.BEDS:
        bed = foley.make_bed(name, 6, rng)
        assert len(bed) == 6 * SR and np.isfinite(bed).all() and abs(float(np.sqrt(np.mean(bed ** 2))) - 1.0) < 0.01
    for name in foley.ONESHOTS:
        shot = foley.make_shot(name, rng)
        assert 0.3 * SR < len(shot) < 5 * SR and np.isfinite(shot).all() and 0.85 < float(np.abs(shot).max()) <= 0.9001


def test_the_plan_is_sparse_and_only_knows_real_sounds():
    items = [foley.BeatSound(beat=n, bed="rain" if n < 5 else "cheese", sfx=["thunder", "laser", "drip", "bird"] if n % 2 else [], certain=True) for n in range(1, 11)]
    plan = foley.clean_plan(items + [foley.BeatSound(beat=99, sfx=["thunder"])], set(range(1, 11)))
    assert [entry["beat"] for entry in plan] == list(range(1, 11))  # a beat that does not exist is dropped
    assert all(len(entry["sfx"]) <= 2 and set(entry["sfx"]) <= set(foley.ONESHOTS) for entry in plan)
    assert plan[0]["bed"] == "rain" and plan[9]["bed"] == ""  # an unknown bed becomes none
    assert sum(1 for entry in plan if entry["sfx"]) <= 2  # at most 25% of the beats carry a single sound
    unsure = foley.clean_plan([foley.BeatSound(beat=1, sfx=["thud"], certain=False)], {1})
    assert unsure[0]["sfx"] == []  # a sound the line does not really describe is dropped


def test_beds_follow_the_scene_and_a_video_is_never_wall_to_wall_ambience():
    timeline = {"total": 100.0, "beats": {n: {"start": (n - 1) * 5.0, "end": n * 5.0} for n in range(1, 21)}}
    plan = [{"beat": n, "bed": "rain" if n <= 4 else ("fire" if 8 <= n <= 9 else ""), "sfx": ["thunder"] if n == 2 else []} for n in range(1, 21)]
    events, beds = foley.schedule(plan, timeline)
    assert beds == [(0.0, 20.0, "rain"), (35.0, 45.0, "fire")] and events == [(5.15, "thunder")]
    one = [{"beat": 1, "bed": "wind", "sfx": []}]  # 5 seconds is too short to be worth a bed
    assert foley.schedule(one, timeline)[1] == []
    wall = [{"beat": n, "bed": "rain" if n <= 12 else "", "sfx": []} for n in range(1, 21)]
    assert foley.schedule(wall, timeline)[1] == []  # 60% of the video would be rain: the shortest bed goes (here the only one)


def test_your_own_file_wins_over_the_sound_the_studio_makes(tmp_path):
    assert foley.library_file(tmp_path, "rain", 0) is None and foley.count_files(tmp_path, "rain") == 0
    (tmp_path / "rain").mkdir()
    (tmp_path / "rain" / "heavy.wav").write_bytes(b"x")
    (tmp_path / "rain" / "notes.txt").write_text("not a sound")
    assert foley.library_file(tmp_path, "rain", 7).name == "heavy.wav" and foley.count_files(tmp_path, "rain") == 1
    assert foley.bed_sound("rain", 3, tmp_path, "ffmpeg", 1) is None  # a file that cannot be read: nothing artificial is played
    assert len(foley.bed_sound("rain", 3, tmp_path, "ffmpeg", 1, synth=True)) >= 3 * SR  # unless the studio may make the sound itself


def test_render_puts_beds_and_single_sounds_on_one_track_that_stays_quiet(tmp_path):
    track = foley.render([(4.0, "thunder"), (9.0, "drip")], [(1.0, 8.0, "rain")], 12.0, None, "ffmpeg", 5, synth=True)
    assert len(track) == 14 * SR and float(np.abs(track).max()) < 0.4
    assert float(np.abs(track[2 * SR:3 * SR]).max()) > 0.01 and float(np.abs(track[11 * SR:]).max()) < 0.001  # rain is there; nothing after the last sound
    rain_level = float(np.sqrt(np.mean(track[2 * SR:3 * SR] ** 2)))
    assert 0.01 < rain_level < 0.05  # well under the voice


def test_the_plan_is_made_once_and_kept(tmp_path, monkeypatch):
    import app.services.llm as llm

    calls = []
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: calls.append(1) or json.dumps({"beats": [{"beat": 1, "bed": "fire", "sfx": ["spark"], "certain": True}]}))
    beats = [{"number": 1, "text": "He struck the flint"}, {"number": 2, "text": "Then it was warm"}]
    first = foley.plan_for(tmp_path, beats, object())
    assert first[0] == {"beat": 1, "bed": "fire", "sfx": ["spark"]} and calls == [1]
    assert foley.plan_for(tmp_path, beats, object()) == first and calls == [1]  # kept
    foley.plan_for(tmp_path, [{"number": 1, "text": "changed"}, beats[1]], object())
    assert calls == [1, 1]  # the narration changed: planned again


def test_a_sound_without_a_file_is_left_out_by_default_and_the_plan_shows_what_is_needed(tmp_path):
    silent = foley.render([(4.0, "thunder")], [(1.0, 8.0, "rain")], 12.0, tmp_path, "ffmpeg", 5)
    assert float(np.abs(silent).max()) == 0.0  # nothing artificial is played
    foley.ensure_folders(tmp_path)
    assert all((tmp_path / name).is_dir() for name in (*foley.BEDS, *foley.ONESHOTS))
    (tmp_path / "rain" / "storm.mp3").write_bytes(b"x")
    plan = [{"beat": 1, "bed": "rain", "sfx": []}, {"beat": 2, "bed": "rain", "sfx": ["thunder"]}, {"beat": 3, "bed": "", "sfx": ["footsteps"]}, {"beat": 4, "bed": "fire", "sfx": ["thunder"]}]
    rows = {row["name"]: row for row in foley.needs(plan, tmp_path)}
    assert rows["rain"]["status"] == "available" and rows["rain"]["times"] == 1 and rows["rain"]["kind"] == "background"  # a bed over two beats is one use
    assert rows["thunder"]["status"] == "needed" and rows["thunder"]["times"] == 2 and rows["thunder"]["folder"] == "assets/sfx/thunder" and rows["thunder"]["search"] == "thunder"
    assert [row["name"] for row in foley.needs(plan, tmp_path)][:2] == ["fire", "rain"]  # the quiet backgrounds come first
