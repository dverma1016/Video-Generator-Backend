"""Topic ideas are scored on real YouTube data for their format, and only good ones are offered."""
import json

import pytest
from fastapi.testclient import TestClient

from app import config as app_config
from app.main import app
from app.services import explainer, topic_intelligence


@pytest.fixture()
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path / "long_videos")
    return tmp_path


def test_only_ideas_with_a_good_score_are_offered_best_first(workdir, monkeypatch):
    ideas = [{"title": f"Idea {n}", "hook": "h", "search": f"idea {n}"} for n in range(6)]
    monkeypatch.setattr(explainer, "topic_agent", lambda: None)
    monkeypatch.setattr(explainer, "topic_ideas", lambda *a, **k: ideas)
    scores = {"idea 0": 40, "idea 1": 72, "idea 2": 55, "idea 3": 54, "idea 4": 61, "idea 5": 10}
    asked = []

    def quick(topic, short=False, search=""):
        asked.append((search, short))
        value = scores[search]
        return {"scores": {"opportunity": value}, "verdict": topic_intelligence.verdict_for(value), "data_warning": ""}

    monkeypatch.setattr(topic_intelligence, "quick_score", quick)
    offered = explainer.topics(short=True)
    assert [idea["title"] for idea in offered] == ["Idea 1", "Idea 4", "Idea 2"]  # 54 and below are left out
    assert offered[0]["score"] == 72 and offered[0]["verdict"] == "strong"
    assert all(short for _, short in asked)  # a Short is scored on Shorts data
    assert explainer.topics(short=True) == offered  # kept for the day
    assert json.loads((workdir / "long_videos" / "topic_ideas_short.json").read_text(encoding="utf-8"))["scored"]


def test_a_short_is_measured_on_shorts_and_a_long_video_on_long_videos(monkeypatch):
    seen = {}

    class Answer:
        status_code = 200

        def json(self):
            return {"items": []}

    def get(url, params=None, **kwargs):
        seen[params.get("videoDuration")] = params.get("q")
        return Answer()

    monkeypatch.setattr(topic_intelligence.httpx, "get", get)
    topic_intelligence._recent_videos("key", "voyager 1 kahan hai", short=True)
    topic_intelligence._recent_videos("key", "voyager 1", short=False)
    assert seen == {"short": "voyager 1 kahan hai", "medium": "voyager 1"}


def test_the_short_search_phrase_is_what_autocomplete_gets(monkeypatch):
    asked = []
    monkeypatch.setattr(topic_intelligence, "autocomplete", lambda query: asked.append(query) or [])
    topic_intelligence._suggestions("A very long idea sentence that nobody would ever type into YouTube search", "voyager kahan hai")
    assert asked == ["voyager kahan hai"]


def test_a_weak_topic_is_not_made_unless_the_creator_insists(workdir, monkeypatch):
    weak = {"id": "a" * 16, "topic": "Weak topic", "verdict": "needs_a_better_angle", "scores": {"opportunity": 31}}
    monkeypatch.setattr(topic_intelligence, "load", lambda token, topic="": weak)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    client = TestClient(app)
    body = {"topic": "Weak topic", "minutes": 6, "analysis_id": "a" * 16}
    refused = client.post("/api/explainer/projects", json=body)
    assert refused.status_code == 409 and "31/100" in refused.json()["detail"]
    assert client.post("/api/explainer/projects", json={**body, "allow_weak": True}).status_code == 202


def test_verdicts_follow_the_minimum_score():
    assert topic_intelligence.verdict_for(54) == "needs_a_better_angle"
    assert topic_intelligence.verdict_for(55) == "promising"
    assert topic_intelligence.verdict_for(70) == "strong"
