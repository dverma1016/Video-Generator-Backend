"""Each video belongs to one YouTube channel: Bink (host character allowed) or Bink AI (no host character at all)."""
import json

import pytest

from app import config as app_config
from app.services import channels, explainer, explainer_package, youtube_upload


@pytest.fixture()
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    return tmp_path


def script_with_bink() -> dict:
    def beat(number: int, bink: str, media: str = "image") -> dict:
        return {"number": number, "text": "x", "delivery": "calm", "image_prompt": "a probe in space", "bink": bink, "media": media, "stock_query": "probe", "impact": False, "pause_before": 0.0}
    return {"title": "T", "title_hindi": "", "hook": "", "setting": "space", "mood": "epic",
            "sections": [{"heading": "A", "summary": "", "beats": [beat(1, "points at the probe"), beat(2, "none", "stock"), beat(3, "none", "diagram")]}]}


def make_project(channel: str | None) -> str:
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir(parents=True)
    extra = {"channel": channel} if channel else {}
    explainer.write_state(project_id, id=project_id, **extra)
    return project_id


def test_unknown_or_missing_channel_is_the_bink_channel():
    assert channels.normalise(None) == "bink" and channels.normalise("???") == "bink"
    assert channels.channel_of({}) == "bink" and channels.has_character({}) is True
    assert channels.has_character("binkai") is False and channels.has_character({"channel": "binkai"}) is False


def test_new_projects_remember_their_channel():
    assert explainer.new_project_settings(False)["channel"] == "bink"
    assert explainer.new_project_settings(True, 60, "binkai")["channel"] == "binkai"
    assert explainer.new_project_settings(False, 0, "junk")["channel"] == "bink"


def test_bink_ai_scripts_never_keep_the_host_or_the_studio_tv(workdir):
    project_id = make_project("binkai")
    script = script_with_bink()
    explainer.write_script_file(project_id, script)
    saved = json.loads((explainer.project_dir(project_id) / "script.json").read_text(encoding="utf-8"))
    beats = [b for s in saved["sections"] for b in s["beats"]]
    assert [b["bink"] for b in beats] == ["none"] * 3 and [b["media"] for b in beats] == ["image"] * 3
    assert all(b["bink"] == "none" for s in script["sections"] for b in s["beats"])  # stripped in place too


def test_an_old_bink_ai_script_is_cleaned_when_it_is_read(workdir):
    project_id = make_project("binkai")
    (explainer.project_dir(project_id) / "script.json").write_text(json.dumps(script_with_bink()), encoding="utf-8")
    beats = [b for s in explainer.read_script(project_id)["sections"] for b in s["beats"]]
    assert all(b["bink"] == "none" and b["media"] == "image" for b in beats)


@pytest.mark.parametrize("channel", ["bink", None])
def test_the_bink_channel_and_old_projects_keep_the_host(workdir, channel):
    project_id = make_project(channel)
    explainer.write_script_file(project_id, script_with_bink())
    beats = [b for s in explainer.read_script(project_id)["sections"] for b in s["beats"]]
    assert beats[0]["bink"] == "points at the probe" and beats[1]["media"] == "stock" and beats[2]["media"] == "diagram"


def test_a_beat_edit_cannot_bring_the_host_into_a_bink_ai_video(workdir):
    project_id = make_project("binkai")
    explainer.write_script_file(project_id, script_with_bink())
    returned = explainer.update_beat(project_id, 1, {"bink": "waves hello"})
    assert returned["bink"] == "none"
    beats = [b for s in explainer.read_script(project_id)["sections"] for b in s["beats"]]
    assert beats[0]["bink"] == "none"


def test_list_projects_tells_the_channel(workdir):
    make_project("binkai")
    make_project(None)
    assert sorted(p["channel"] for p in explainer.list_projects()) == ["bink", "binkai"]


def test_bink_ai_thumbnail_prompt_has_no_bink():
    concept = explainer_package.ThumbConcept(text="1 DIN", scene="a probe far from the Sun")
    plain = explainer_package.external_thumbnail_prompt(concept, {"title": "Voyager"}, 0, character=False)
    assert "bink" not in plain.lower() and "channel_direction" not in plain and "NO cartoon mascot" in plain
    assert "LOCK BINK" in explainer_package.external_thumbnail_prompt(concept, {"title": "Voyager"}, 0)


def test_bink_ai_script_prompts_get_the_no_host_rule(monkeypatch):
    from app.services import explainer_story

    seen: list[str] = []

    def fake_ask(agent, system, request, model, **kwargs):
        seen.append(system)
        raise RuntimeError("stop")

    monkeypatch.setattr(explainer_story, "_ask", fake_ask)
    for flag in (True, False):
        with pytest.raises(RuntimeError):
            explainer_story.write_script(None, "topic", 3, "hi", "Bink", no_character=flag)
    assert channels.NO_CHARACTER_RULE in seen[0] and channels.NO_CHARACTER_RULE not in seen[1]


def test_each_channel_has_its_own_login():
    class Cfg:
        youtube_client_id, youtube_client_secret, youtube_refresh_token = "id", "secret", "token-bink"
        binkai_youtube_client_id = binkai_youtube_client_secret = ""
        binkai_youtube_refresh_token = ""

    cfg = Cfg()
    assert youtube_upload.configured(cfg, "bink") and not youtube_upload.configured(cfg, "binkai")
    cfg.binkai_youtube_refresh_token = "token-ai"
    assert youtube_upload.credentials(cfg, "binkai") == ("id", "secret", "token-ai")  # the OAuth client is shared when none is set for it
    assert youtube_upload.credentials(cfg, "bink")[2] == "token-bink"
    with pytest.raises(ValueError):
        youtube_upload.credentials(cfg, "nope")
