import subprocess
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services import short_review
from app.services.cloudflare_images import ImageFlagged, ImageQuotaExhausted
from app.services.orchestrator import AwaitingApproval, AwaitingQuota, PipelineOrchestrator


def test_a_short_video_stops_at_each_review_step_until_it_is_approved(tmp_path):
    assert short_review.needs_approval(tmp_path, "script") and short_review.needs_approval(tmp_path, "images")
    with pytest.raises(AwaitingApproval) as stop:
        PipelineOrchestrator._gate(tmp_path, "script")
    assert stop.value.gate == "script" and short_review.read(tmp_path)["gate"] == "script"
    assert short_review.grant(tmp_path) == "script"
    PipelineOrchestrator._gate(tmp_path, "script")  # approved: goes on
    with pytest.raises(AwaitingApproval):
        PipelineOrchestrator._gate(tmp_path, "images")  # the next step is still waiting
    assert short_review.grant(tmp_path) == "images"
    assert short_review.grant(tmp_path) is None  # nothing is waiting any more: nothing to approve


def test_an_old_auto_approve_flag_cannot_skip_legacy_short_reviews(tmp_path):
    short_review.write(tmp_path, auto=True)
    for gate in ("script", "images", "voice"):
        with pytest.raises(AwaitingApproval) as stop:
            PipelineOrchestrator._gate(tmp_path, gate)
        assert stop.value.gate == gate
        assert short_review.grant(tmp_path) == gate
        PipelineOrchestrator._gate(tmp_path, gate)


def test_a_new_picture_is_asked_for_with_a_different_look(tmp_path):
    assert short_review.variant_suffix(tmp_path, 3) == ""
    short_review.bump_variant(tmp_path, 3)
    assert "different" in short_review.variant_suffix(tmp_path, 3) and short_review.variant_suffix(tmp_path, 4) == ""
    assert short_review.next_midnight_utc() > datetime.now(timezone.utc)


def test_a_used_up_picture_limit_pauses_the_video_and_keeps_the_finished_pictures():
    orchestrator = PipelineOrchestrator.__new__(PipelineOrchestrator)
    db, job = SimpleNamespace(commit=lambda: None), SimpleNamespace(stage="", progress=0, log_text="")
    made = []

    def paint(task):
        if len(made) >= 2:
            raise ImageQuotaExhausted("used up")
        made.append(task[0])
        return task[0]

    jobs = [(f"scene {n}", "p", None, []) for n in range(5)]
    with pytest.raises(AwaitingQuota) as paused:
        orchestrator._run_paint_jobs(db, job, jobs, paint, SimpleNamespace(is_set=lambda: False), progress=(10, 40), noun="scene image")
    assert "2 of 5" in str(paused.value) and len(made) == 2


def test_the_short_painter_attaches_the_character_sheets_and_converts_to_png(tmp_path, monkeypatch):
    from app.config import get_config
    from app.services import cloudflare_painter as painter

    config = get_config()
    monkeypatch.setattr(config, "cloudflare_account_id", "a")
    monkeypatch.setattr(config, "cloudflare_api_token", "t")
    sheets = []
    for name in ("character_a.png", "character_b.png"):
        path = tmp_path / name
        path.write_bytes(b"png")
        sheets.append(path)
    calls = []

    def fake_generate(self, prompt, destination, reference=None, extras=()):
        calls.append((reference, tuple(extras)))
        if reference is not None:
            raise ImageFlagged("blocked")  # the first try, with the references, is blocked
        destination.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:size=64x112", "-frames:v", "1", str(destination)], check=True)

    monkeypatch.setattr(painter.CloudflareImages, "generate", fake_generate)
    target = tmp_path / "images" / "scene_001.png"
    painter.CloudflarePainter("ffmpeg").generate("a scene", target, references=sheets)
    assert calls[0] == (sheets[0], (sheets[1],)) and calls[1] == (None, ())  # references first, then without them
    assert target.read_bytes()[:4] == b"\x89PNG" and not target.with_suffix(".jpg").exists()


def test_close_picture_has_its_own_variant_counter(tmp_path):
    short_review.bump_variant(tmp_path, 3 + short_review.SECOND)
    assert short_review.variant_suffix(tmp_path, 3) == "" and short_review.variant_suffix(tmp_path, 3 + short_review.SECOND) != ""
    short_review.write(tmp_path, second_pictures=True)
    assert short_review.read(tmp_path)["second_pictures"] is True
