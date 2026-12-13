"""The live log at the bottom of the studio: one short line for everything a project says, in every stage."""
from app import config as app_config
from app.services import explainer


def new_project(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    return explainer.create_import("TITLE: x\n## One\n" + "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है।\n" * 12)["id"]


def lines(pid):
    return [(event["stage"], event["level"], event["text"]) for event in explainer.read_state(pid).get("activity", [])]


def test_every_new_message_is_one_line_and_the_same_message_is_not_repeated(tmp_path, monkeypatch):
    pid = new_project(tmp_path, monkeypatch)
    explainer.write_state(pid, stage="voice", message="Voice 1 of 12")
    explainer.write_state(pid, stage="voice", message="Voice 1 of 12")  # nothing new
    explainer.write_state(pid, stage="rendering", message="Preparing the final render")
    assert [text for _, _, text in lines(pid)][-2:] == ["Voice 1 of 12", "Preparing the final render"]


def test_a_counter_moves_in_place_instead_of_adding_a_line_per_picture(tmp_path, monkeypatch):
    pid = new_project(tmp_path, monkeypatch)
    explainer.write_state(pid, stage="images", message="Pictures 0 of 91")
    for done in range(1, 41):
        explainer.write_state(pid, stage="images", message=f"Pictures {done} of 91")
    events = [event for event in explainer.read_state(pid)["activity"] if event["stage"] == "images"]
    assert len(events) == 1 and events[0]["text"] == "Pictures 40 of 91"


def test_stopping_and_finishing_are_marked_with_their_level(tmp_path, monkeypatch):
    pid = new_project(tmp_path, monkeypatch)
    explainer.write_state(pid, status="paused", message="Paused by a provider limit")
    explainer.write_state(pid, status="failed")
    explainer.write_state(pid, status="completed", message="Video ready (7.4 minutes)")
    assert [level for _, level, _ in lines(pid)][-3:] == ["warn", "error", "ok"]


def test_the_log_is_capped(tmp_path, monkeypatch):
    pid = new_project(tmp_path, monkeypatch)
    for number in range(250):
        explainer.write_state(pid, stage="script", message=f"Step {number}: something different")
    assert len(explainer.read_state(pid)["activity"]) == explainer.ACTIVITY_LIMIT
