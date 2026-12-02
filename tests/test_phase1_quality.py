import json

import pytest

from app.services import production_quality, topic_intelligence


def test_topic_score_rewards_demand_and_momentum_but_counts_competition():
    quiet = topic_intelligence._score(["one"], [])
    active = topic_intelligence._score(
        [f"idea {index}" for index in range(12)],
        [{"views_per_day": 12_000, "days": 20}, {"views_per_day": 4_000, "days": 70}],
    )
    assert active["demand"] > quiet["demand"]
    assert active["momentum"] > quiet["momentum"]
    assert active["competition"] > quiet["competition"]
    assert 0 <= active["opportunity"] <= 100


def test_visual_bible_is_saved_into_the_script_and_is_reused(monkeypatch):
    script = {"title": "A", "hook": "B", "setting": "C", "sections": [{"beats": [{"number": 1, "text": "line", "image_prompt": "scene"}]}]}
    answer = production_quality.VisualBible(
        art_direction="one film", palette=["amber"], lighting="sunset", camera_language="wide then close",
        continuity_rules=["same clothes"], forbidden=["modern cars"],
    ).model_dump_json()
    monkeypatch.setattr(production_quality, "ask_json", lambda *args, **kwargs: answer)
    bible = production_quality.visual_bible(script, object())
    assert bible["art_direction"] == "one film" and script["visual_bible"] == bible
    assert "same clothes" in production_quality.bible_prompt(script)


def test_script_quality_gate_requires_85_and_no_critical_issue(tmp_path, monkeypatch):
    script = {"title": "A", "hook": "B", "setting": "C", "sections": [{"beats": [{"number": 1, "text": "line", "image_prompt": "scene"}]}]}
    response = production_quality.QualityReview(score=84, critical_issues=[], fixes=["stronger hook"]).model_dump_json()
    monkeypatch.setattr(production_quality, "ask_json", lambda *args, **kwargs: response)
    report = production_quality.review(tmp_path, script, object())
    assert report["score"] == 84 and report["passed"] is False
    saved = json.loads((tmp_path / production_quality.QUALITY_FILE).read_text(encoding="utf-8"))
    assert saved == report


def test_unavailable_showrunner_is_visible_and_never_silently_passes(tmp_path, monkeypatch):
    script = {"title": "A", "hook": "B", "setting": "C", "sections": [{"beats": [{"number": 1, "text": "line", "image_prompt": "scene"}]}]}
    monkeypatch.setattr(production_quality, "ask_json", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("busy")))
    report = production_quality.review(tmp_path, script, object())
    assert report["available"] is False and report["passed"] is False
    assert "unavailable" in report["fixes"][0]
