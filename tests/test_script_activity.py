import json

import pytest

from app.config import get_config
from app.services import explainer


@pytest.mark.parametrize("imported", [False, True])
def test_script_activity_reports_the_current_section_and_checkpoint(tmp_path, monkeypatch, imported):
    monkeypatch.setattr(get_config(), "explainer_output_dir", tmp_path)
    pid = explainer.reserve_project_id()
    root = explainer.project_dir(pid)
    explainer.write_state(pid, id=pid, topic="A space mystery", minutes=6, language="hi", status="running")
    if imported:
        (root / "script_source.txt").write_text("Original narration", encoding="utf-8")

    first = {"text": "पहला सुराग रोशनी में मिला।"}
    second = {"text": "एक नया सवाल सामने आया।"}

    def draft(_agent, _source, *args, **kwargs):
        progress, checkpoint, save = args[-3:]
        expected_start = "import" if imported else "outline"
        assert explainer.read_state(pid)["script_events"][-1]["phase"] == expected_start
        checkpoint["sections"] = {}
        if not imported:
            checkpoint["outline"] = {}
            save(checkpoint)
        progress(0, 2, "The clue")
        running = explainer.read_state(pid)
        assert running["script_progress"] == {"done": 0, "total": 2, "current": "The clue"}
        assert running["message"].startswith("Directing" if imported else "Writing")
        checkpoint["sections"]["1"] = {"beats": [first]} if imported else [first]
        save(checkpoint)
        saved = explainer.read_state(pid)
        assert saved["script_progress"]["preview"] == [first["text"]]
        assert saved["script_events"][-1]["phase"] == "saved"
        assert (root / "script_parts.json").is_file()
        progress(1, 2, "The reveal")
        checkpoint["sections"]["2"] = {"beats": [second]} if imported else [second]
        save(checkpoint)
        progress(2, 2, "")
        return {"title": "A space mystery", "sections": [{"heading": "The reveal", "beats": [second]}]}

    monkeypatch.setattr(explainer, "plan_sounds", lambda *args: None)
    if imported:
        monkeypatch.setattr(explainer.script_import, "build", draft)
    else:
        monkeypatch.setattr(explainer, "write_script", draft)
    explainer.stage_script(pid)
    assert explainer.wait_at(pid, "script")
    state = explainer.read_state(pid)
    assert state["script_progress"]["done"] == 2
    assert state["script_progress"]["preview"] == [second["text"]]
    assert state["script_events"][-1]["phase"] == "review"
    assert state["status"] == "awaiting_approval"
    assert not (root / "script_parts.json").exists()


def test_resumed_script_reports_saved_progress_without_replaying_finished_sections(tmp_path, monkeypatch):
    monkeypatch.setattr(get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "plan_sounds", lambda *args: None)
    pid = explainer.reserve_project_id()
    root = explainer.project_dir(pid)
    explainer.write_state(pid, id=pid, topic="A space mystery", minutes=6, language="hi", status="running")
    (root / "script_parts.json").write_text(json.dumps({"sections": {"1": [{"text": "Already saved."}]}}), encoding="utf-8")

    def draft(agent, topic, minutes, language, character, progress, parts, save, **kwargs):
        progress(0, 2, "Already saved")
        state = explainer.read_state(pid)
        assert len(state["script_events"]) == 1 and state["script_events"][0]["phase"] == "resume"
        assert state["script_progress"]["done"] == 1
        progress(1, 2, "New section")
        assert explainer.read_state(pid)["script_progress"]["current"] == "New section"
        return {"title": "A space mystery", "sections": []}

    monkeypatch.setattr(explainer, "write_script", draft)
    explainer.stage_script(pid)
    explainer.write_state(pid, status="paused", message="internal provider details")
    assert explainer.read_state(pid)["script_events"][-1]["phase"] == "pause"
    assert "internal provider details" not in str(explainer.read_state(pid)["script_events"])
