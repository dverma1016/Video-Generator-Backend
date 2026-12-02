import threading
import time

from app.services import explainer
from app.services.explainer import _Line


def _wait_until(condition, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def _worker(line: _Line, name: str, order: list[str], release: threading.Event):
    def run():
        with line.turn(name):
            order.append(name)
            release.wait(3)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_projects_take_their_turn_first_come_first_served():
    line, order, release = _Line(), [], threading.Event()
    threads = []
    for name in ("a", "b", "c"):
        threads.append(_worker(line, name, order, release))
        assert _wait_until(lambda n=name: n == line.snapshot()[0] or n in line.snapshot()[1])
    release.set()
    for thread in threads:
        thread.join(3)
    assert order == ["a", "b", "c"]


def test_a_waiting_project_moved_to_the_front_goes_next():
    line, order, release = _Line(), [], threading.Event()
    threads = [_worker(line, "a", order, release)]
    assert _wait_until(lambda: line.snapshot()[0] == "a")
    for name in ("b", "c", "d"):
        threads.append(_worker(line, name, order, release))
        assert _wait_until(lambda n=name: n in line.snapshot()[1])
    assert line.move_to_front("d") and line.snapshot() == ("a", ["d", "b", "c"])
    release.set()
    for thread in threads:
        thread.join(3)
    assert order == ["a", "d", "b", "c"]


def test_a_place_taken_with_join_cannot_be_overtaken():
    line = _Line()
    line.join("late", front=True)
    line.join("other")
    assert line.snapshot() == (None, ["late", "other"])
    assert line.move_to_front("missing") is False


def _project(tmp_path, monkeypatch, *ids_and_status):
    monkeypatch.setattr(explainer, "root_dir", lambda: tmp_path)
    for project_id, status in ids_and_status:
        (tmp_path / project_id).mkdir()
        explainer.write_state(project_id, id=project_id, status=status)


def test_run_now_makes_the_working_video_step_aside_and_continue_right_after(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch, ("2026-01-01_001", "queued"), ("2026-01-01_002", "queued"), ("2026-01-01_003", "paused"))
    monkeypatch.setattr(explainer, "_one_at_a_time", _Line())
    order: list[str] = []
    gate = threading.Event()

    def fake_run(project_id):
        order.append(project_id)
        explainer.write_state(project_id, status="running")
        if project_id == "2026-01-01_001" and order.count("2026-01-01_001") == 1:
            while True:  # a long job reporting progress until it is asked to make way
                gate.set()
                time.sleep(0.01)
                explainer.write_state(project_id, message="making pictures")
        explainer.write_state(project_id, status="completed")

    monkeypatch.setattr(explainer, "run", fake_run)
    explainer.start("2026-01-01_001")
    assert gate.wait(3)
    explainer.start("2026-01-01_002")
    assert _wait_until(lambda: "2026-01-01_002" in explainer.queue()["waiting"])

    explainer.run_now("2026-01-01_003")

    assert _wait_until(lambda: explainer.read_state("2026-01-01_002")["status"] == "completed", 5)
    assert order == ["2026-01-01_001", "2026-01-01_003", "2026-01-01_001", "2026-01-01_002"]
    assert explainer.read_state("2026-01-01_001")["status"] == "completed"


def test_run_next_refuses_a_video_that_waits_for_approval(tmp_path, monkeypatch):
    import pytest

    _project(tmp_path, monkeypatch, ("2026-01-01_004", "awaiting_approval"))
    monkeypatch.setattr(explainer, "_one_at_a_time", _Line())
    with pytest.raises(ValueError, match="approval"):
        explainer.run_next("2026-01-01_004")


def test_paused_project_releases_slot_and_cancelled_waiter_never_runs(tmp_path, monkeypatch):
    first, second, cancelled, last = (f"2026-01-01_{index:03d}" for index in range(10, 14))
    _project(tmp_path, monkeypatch, *((pid, "queued") for pid in (first, second, cancelled, last)))
    monkeypatch.setattr(explainer, "_one_at_a_time", _Line(slots=2))
    pause_first, finish_second = threading.Event(), threading.Event()
    started: list[str] = []

    def fake_run(project_id):
        started.append(project_id)
        explainer.write_state(project_id, status="running")
        if project_id == first:
            pause_first.wait(3)
            explainer.write_state(project_id, status="paused", message="Provider quota")
        elif project_id == second:
            finish_second.wait(3)
            explainer.write_state(project_id, status="completed")
        else:
            explainer.write_state(project_id, status="completed")

    monkeypatch.setattr(explainer, "run", fake_run)
    try:
        for project_id in (first, second, cancelled, last):
            assert explainer.start(project_id)
        assert _wait_until(lambda: set(started) == {first, second})
        assert explainer.queue()["waiting"] == [cancelled, last]
        assert set(explainer.queue()["active"]) == {first, second}
        assert explainer.cancel(cancelled)["status"] == "cancelled"
        pause_first.set()
        assert _wait_until(lambda: explainer.read_state(last)["status"] == "completed")
        assert explainer.read_state(first)["status"] == "paused"
        assert explainer.read_state(second)["status"] == "running"
        assert cancelled not in started
    finally:
        pause_first.set()
        finish_second.set()
        assert _wait_until(lambda: not set((first, second, cancelled, last)) & explainer._running)


def test_one_damaged_project_does_not_hide_the_others(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch, ("2026-01-01_005", "queued"))
    (tmp_path / "2026-01-01_006").mkdir()
    (tmp_path / "2026-01-01_006" / "state.json").write_text("", encoding="utf-8")  # emptied by a stop in the middle of a write
    listed = {item["id"]: item["status"] for item in explainer.list_projects()}
    assert listed == {"2026-01-01_006": "failed", "2026-01-01_005": "queued"}


def test_a_state_write_never_leaves_a_half_written_file(tmp_path, monkeypatch):
    _project(tmp_path, monkeypatch, ("2026-01-01_007", "queued"))
    explainer.write_state("2026-01-01_007", message="still whole")
    assert explainer.read_state("2026-01-01_007")["message"] == "still whole"
    assert not (tmp_path / "2026-01-01_007" / "state.json.part").exists()
