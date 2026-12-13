import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import config as app_config
from app.services import explainer, explainer_story
from app.services.cloudflare_images import ImageQuotaExhausted
from app.services.explainer_story import Beat, OutlineSection, check_section, flat_beats, normalize_counts, write_script
from app.services.voice_agent import VoicePaused, VoiceStudio, build_blocks

HINDI = "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है"


def beat(text: str = HINDI, bink: str = "none", impact: bool = False) -> dict:
    return {"text": text, "delivery": "curious", "image_prompt": "a sunny valley with a campfire", "bink": bink, "impact": impact, "pause_before": 0.0}


def script_with(counts: list[int]) -> dict:
    return {
        "title": "Test video", "title_hindi": "", "hook": "", "setting": "a sunny prehistoric valley", "mood": "warm",
        "sections": [{"heading": f"Section {i + 1}", "summary": "", "beats": [beat() for _ in range(n)]} for i, n in enumerate(counts)],
    }


@pytest.fixture()
def workdir(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    return tmp_path


def test_beat_counts_are_scaled_to_the_target():
    sections = [OutlineSection(heading=str(i), summary="", beats=n) for i, n in enumerate([5, 12, 12, 12, 10, 8])]
    counts = normalize_counts(sections, 72)
    assert abs(sum(counts) - 72) <= 3 and min(counts) >= 3


def test_section_check_catches_wrong_count_language_and_length():
    good = [Beat(text=HINDI, image_prompt="x") for _ in range(10)]
    assert check_section(good, 10, "hi") == ""
    assert "exactly 10" in check_section(good[:3], 10, "hi")
    english = [Beat(text="This is plain English narration for a section", image_prompt="x") for _ in range(10)]
    assert "Devanagari" in check_section(english, 10, "hi")
    assert check_section(english, 10, "en") == ""
    long = [Beat(text="word " * 40, image_prompt="x") for _ in range(10)]
    assert "too long" in check_section(long, 10, "en")


def test_picture_prompt_sends_the_character_only_when_the_beat_has_him():
    look = "Bink: a young Indian host in an orange overshirt"
    with_bink = explainer.build_image_prompt(beat(bink="points at a painting"), "a valley", look)
    without = explainer.build_image_prompt(beat(), "a valley", look)
    assert "reference image" in with_bink and "points at a painting" in with_bink and "16:9" in with_bink
    assert "reference image" not in without and "No characters" in without


def test_long_still_beats_stay_one_continuous_animated_shot():
    script = script_with([2])
    timeline = {"total": 20.0, "beats": {1: {"start": 0.0, "end": 5.0}, 2: {"start": 5.0, "end": 20.0}}}
    shots = explainer.make_shots(flat_beats(script), timeline, Path("images"))
    assert [s.beat for s in shots] == [1, 2]
    assert shots[0].start == 0.0 and shots[-1].start + shots[-1].duration == pytest.approx(20.0)
    assert all(abs(a.start + a.duration - b.start) < 1e-6 for a, b in zip(shots, shots[1:]))
    assert [s.punch_in for s in shots] == [False, False]
    assert [s.zoom for s in shots] == [1.0, 1.0]


def test_a_normal_still_beat_is_not_repeated_as_a_close_crop():
    script = script_with([1])
    timeline = {"total": 6.5, "beats": {1: {"start": 0.0, "end": 6.5}}}
    shots = explainer.make_shots(flat_beats(script), timeline, Path("images"))
    assert len(shots) == 1 and shots[0].duration == pytest.approx(6.5)
    assert shots[0].zoom == 1.0 and shots[0].new_picture and not shots[0].punch_in


def test_chapters_start_at_zero_and_follow_the_sections():
    script = script_with([3, 4, 5])
    timeline = {"beats": {n: {"start": float(n * 10 - 10)} for n in range(1, 13)}}
    lines = explainer.chapters(script, timeline).splitlines()
    assert lines == ["0:00 Section 1", "0:30 Section 2", "1:10 Section 3"]


def test_project_ids_are_dated_serials(workdir):
    first = explainer.new_id()
    (workdir / first).mkdir()
    assert first.endswith("_001") and explainer.new_id().endswith("_002")
    with pytest.raises(ValueError):
        explainer.project_dir("../escape")


def test_images_pause_when_the_daily_quota_is_used_up_and_keep_finished_pictures(workdir, monkeypatch):
    config = app_config.get_config()
    monkeypatch.setattr(config, "cloudflare_account_id", "a")
    monkeypatch.setattr(config, "cloudflare_api_token", "t")
    reference = workdir / "ref.png"
    reference.write_bytes(b"x")
    monkeypatch.setattr(config, "explainer_character_image", reference)
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="running")
    made = []

    class Fake:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, destination, reference=None):
            if len(made) >= 2:
                raise ImageQuotaExhausted("used up")
            made.append(destination.name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"jpg")

    monkeypatch.setattr(explainer, "CloudflareImages", Fake)
    monkeypatch.setattr(explainer, "IMAGE_WORKERS", 1)
    script = script_with([3, 3])
    with pytest.raises(explainer.Paused) as paused:
        explainer.stage_images(project_id, script)
    assert paused.value.resume_after > datetime.now(timezone.utc)
    assert len(list((explainer.project_dir(project_id) / "images").glob("beat_*.jpg"))) == 2
    assert explainer.read_state(project_id)["images"]["done"] == 2


def test_editing_a_picture_prompt_deletes_that_picture_and_the_old_video(workdir):
    project_id = explainer.new_id()
    root = explainer.project_dir(project_id)
    (root / "images").mkdir(parents=True)
    explainer.write_script_file(project_id, script_with([3]))
    (root / "images" / explainer.image_name(2)).write_bytes(b"jpg")
    (root / "final.mp4").write_bytes(b"mp4")
    changed = explainer.update_beat(project_id, 2, {"image_prompt": "a mammoth at dawn", "text": "  नया   वाक्य  "})
    assert changed["image_prompt"] == "a mammoth at dawn" and changed["text"] == "नया वाक्य"
    assert not (root / "images" / explainer.image_name(2)).exists() and not (root / "final.mp4").exists()
    with pytest.raises(IndexError):
        explainer.update_beat(project_id, 9, {"text": "x"})


def test_voice_takes_are_long_and_hindi_voices_are_used():
    beats = [{"beat_number": n, "speaker": "narrator", "text": HINDI, "delivery": "curious", "pause_before": 0.0} for n in range(1, 21)]
    short = build_blocks(beats)
    long = build_blocks(beats, max_chars=520)
    assert len(long) < len(short) and all(len(block.text) <= 520 + len(HINDI) for block in long)
    studio = VoiceStudio(engine="gemini", ffmpeg="ffmpeg", ffprobe="ffprobe", gemini_key="k", gemini_model="m", openai_key="", voices={}, genders={}, language="hi")
    assert studio.edge_voices["male"] == "hi-IN-MadhurNeural"


def test_a_patient_voice_studio_pauses_instead_of_switching_voice(tmp_path, monkeypatch):
    studio = VoiceStudio(engine="gemini", ffmpeg="ffmpeg", ffprobe="ffprobe", gemini_key="k", gemini_model="m", openai_key="", voices={"narrator": "Charon"}, genders={"narrator": "male"}, allow_edge_fallback=False)

    def out_of_quota(*args, **kwargs):
        raise RuntimeError("Every Gemini voice model has used its free daily quota")

    monkeypatch.setattr(studio, "_gemini_pcm", out_of_quota)
    block = build_blocks([{"beat_number": 1, "speaker": "narrator", "text": HINDI, "delivery": "curious", "pause_before": 0.0}])[0]
    with pytest.raises(VoicePaused):
        studio.synthesize(block, tmp_path)


class FakeAgent:
    """Answers the outline and section requests with canned JSON, and counts the calls."""

    def __init__(self):
        self.calls = 0

    def _json(self, system, user, schema, *, temperature, timeout):
        self.calls += 1
        if "Outline" in schema.get("title", ""):
            sections = [{"heading": f"भाग {i}", "summary": "s", "beats": 5} for i in range(1, 4)]
            return json.dumps({"title": "T", "title_hindi": "टी", "hook": HINDI, "setting": "a valley", "mood": "warm", "sections": sections})
        wanted = int(user.split("Number of beats: exactly ")[1].split(".")[0])
        return json.dumps({"beats": [{"text": HINDI, "delivery": "curious", "image_prompt": "a valley", "bink": "waves", "impact": i == 1} for i in range(wanted)]})


def test_the_script_is_written_in_steps_and_a_stopped_run_continues(monkeypatch):
    agent = FakeAgent()
    saved: list[dict] = []
    script = write_script(agent, "topic", 1, "hi", "Bink", None, {}, lambda parts: saved.append(json.loads(json.dumps(parts))))
    assert agent.calls == 1 + len(script["sections"])
    assert all(len(section["beats"]) >= 3 for section in script["sections"]) and script["mood"] == "calm"
    assert script["sections"][0]["beats"][0]["pause_before"] == 0.6 and not script["sections"][0]["beats"][0]["impact"]
    partial = saved[1]  # the outline and the first section were written when it stopped
    assert set(partial["sections"]) == {"1"}
    again = FakeAgent()
    resumed = write_script(again, "topic", 1, "hi", "Bink", None, partial, None)
    assert again.calls == len(script["sections"]) - 1 and resumed["sections"][0] == script["sections"][0]


def test_explainer_topics_are_cached_for_the_day(tmp_path):
    class Agent:
        calls = 0

        def _json(self, *args, **kwargs):
            Agent.calls += 1
            return json.dumps({"ideas": [{"title": "Why do we dream?", "hook": "h"}]})

    path = tmp_path / "ideas.json"
    first = explainer_story.cached_topic_ideas(path, Agent(), "science", [])
    second = explainer_story.cached_topic_ideas(path, Agent(), "science", [])
    assert first == second and Agent.calls == 1


def test_a_flagged_picture_is_remade_without_the_character_before_its_neighbour_is_used(workdir, monkeypatch):
    from app.services.cloudflare_images import ImageFlagged

    config = app_config.get_config()
    monkeypatch.setattr(config, "cloudflare_account_id", "a")
    monkeypatch.setattr(config, "cloudflare_api_token", "t")
    reference = workdir / "ref.png"
    reference.write_bytes(b"x")
    monkeypatch.setattr(config, "explainer_character_image", reference)
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="running")
    calls = []

    class Fake:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, destination, reference=None):
            calls.append((destination.name, reference is not None))
            if reference is not None and destination.name == explainer.image_name(1):
                raise ImageFlagged("blocked")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"picture")

    monkeypatch.setattr(explainer, "CloudflareImages", Fake)
    monkeypatch.setattr(explainer, "IMAGE_WORKERS", 1)
    script = script_with([2])
    script["sections"][0]["beats"][0]["bink"] = "waves"
    explainer.stage_images(project_id, script)
    assert (explainer.project_dir(project_id) / "images" / explainer.image_name(1)).is_file()
    assert (explainer.image_name(1), True) in calls and (explainer.image_name(1), False) in calls
    assert "warnings" not in explainer.read_state(project_id)


def test_a_picture_the_filter_keeps_blocking_is_replaced_by_its_neighbour(workdir, monkeypatch):
    from app.services.cloudflare_images import ImageFlagged

    config = app_config.get_config()
    monkeypatch.setattr(config, "cloudflare_account_id", "a")
    monkeypatch.setattr(config, "cloudflare_api_token", "t")
    reference = workdir / "ref.png"
    reference.write_bytes(b"x")
    monkeypatch.setattr(config, "explainer_character_image", reference)
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="running")

    class Fake:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, prompt, destination, reference=None):
            if destination.name == explainer.image_name(2):
                raise ImageFlagged("blocked")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"picture " + destination.name.encode())

    monkeypatch.setattr(explainer, "CloudflareImages", Fake)
    explainer.stage_images(project_id, script_with([3]))
    folder = explainer.project_dir(project_id) / "images"
    assert (folder / explainer.image_name(2)).is_file() and len(list(folder.glob("beat_*.jpg"))) == 3
    assert "Picture 2" in explainer.read_state(project_id)["warnings"][0]


def test_the_client_softens_a_flagged_prompt_then_gives_up(monkeypatch, tmp_path):
    from app.services import cloudflare_images as cf

    seen = []

    class Response:
        status_code = 400
        text = '{"errors":[{"message":"AiError: Your output has been flagged. Please choose another prompt"}]}'

    def fake_post(url, headers=None, files=None, timeout=None):
        seen.append(("input_image_0" in files, files["prompt"][1]))
        return Response()

    monkeypatch.setattr(cf.httpx, "post", fake_post)
    reference = tmp_path / "ref.png"
    reference.write_bytes(b"x")
    with pytest.raises(cf.ImageFlagged):
        cf.CloudflareImages("a", "t", "m").generate("a valley", tmp_path / "out.jpg", reference)
    assert len(seen) == 3 and all(has_reference for has_reference, _ in seen)  # the character reference is never dropped: a look-alike would not match the other pictures
    assert cf.SOFTER in seen[1][1] and cf.COVERED in seen[2][1]


def test_waits_follow_what_the_service_says_and_hopeless_requests_are_not_retried():
    from app.services import chat_api

    message = "Rate limit reached for model `openai/gpt-oss-120b` on tokens per minute (TPM): Limit 8000, Used 5420, Requested 3100. Please try again in 1m3.2s."
    assert chat_api.retry_wait(message, {}, 0) == pytest.approx(64.7)
    assert chat_api.retry_wait("busy", {"retry-after": "12"}, 0) == 13.0
    assert chat_api.retry_wait("busy", {}, 1) == 12.0
    assert not chat_api.too_large(message)
    assert chat_api.too_large("Limit 8000, Used 0, Requested 9500")


def test_a_limit_pauses_the_video_instead_of_failing_it(workdir, monkeypatch):
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="queued", auto_approve=True)

    def busy(_project_id):
        raise RuntimeError("Gemini failed (overloaded); the Groq backup failed too (Rate limit reached ... 429)")

    monkeypatch.setattr(explainer, "stage_script", busy)
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert state["status"] == "paused" and "continues by itself" in state["message"] and state["auto_retries"] == 1
    assert datetime.fromisoformat(state["resume_after"]) > datetime.now(timezone.utc)
    monkeypatch.setattr(explainer, "stage_script", lambda _id: (_ for _ in ()).throw(RuntimeError("The character picture is missing: x")))
    explainer.run(project_id)
    assert explainer.read_state(project_id)["status"] == "failed"  # a real problem is not retried forever


def test_the_daily_limit_waits_longer_than_a_busy_moment():
    assert explainer.pause_for("Groq daily limit reached: tokens per day (TPD)")[1] == 120
    assert explainer.pause_for("503 high demand")[1] == 4
    assert explainer.pause_for("FFmpeg failed: bad filter") is None


def _speech_like_wav(path, seconds: float, gap: float = 0.0):
    """Bursts of tone (counted as speech) with optional silent gaps, 16-bit mono."""
    import wave

    import numpy as np

    rate, parts, t = 22050, [], 0.0
    while t < seconds:
        burst = 0.5
        parts.append((0.3 * np.sin(2 * np.pi * 220 * np.arange(int(burst * rate)) / rate) * 32767).astype(np.int16))
        t += burst
        if gap:
            parts.append(np.zeros(int(gap * rate), dtype=np.int16))
            t += gap
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(np.concatenate(parts).tobytes())


def test_every_voice_take_is_brought_to_the_same_comfortable_pace(tmp_path):
    studio = VoiceStudio(engine="gemini", ffmpeg="ffmpeg", ffprobe="ffprobe", gemini_key="k", gemini_model="m", openai_key="", voices={}, genders={}, speaking_rate=2.3)
    words = " ".join(["शब्द"] * 36)
    block = build_blocks([{"beat_number": 1, "speaker": "narrator", "text": words, "delivery": "curious", "pause_before": 0.0}])[0]
    fast = tmp_path / "fast.wav"
    _speech_like_wav(fast, 10.0)  # 36 words in about 10 s of speech: 3.6 words a second
    slow = tmp_path / "slow.wav"
    _speech_like_wav(slow, 30.0, gap=0.05)  # 36 words in about 30 s: about 1.2 words a second
    assert studio._speed_for_rate(block, {"wav": fast}) == pytest.approx(0.85, abs=0.01)  # slowed down, but never below the natural limit
    assert studio._speed_for_rate(block, {"wav": slow}) == pytest.approx(1.15, abs=0.01)  # sped up, but never beyond the natural limit
    medium = tmp_path / "medium.wav"
    _speech_like_wav(medium, 15.65)  # about 2.3 words a second: left alone
    assert studio._speed_for_rate(block, {"wav": medium}) == pytest.approx(1.0, abs=0.05)
    assert VoiceStudio(engine="gemini", ffmpeg="f", ffprobe="f", gemini_key="k", gemini_model="m", openai_key="", voices={}, genders={})._speed_for_rate(block, {"wav": fast}) == 1.0


def _stubbed_project(workdir, monkeypatch, auto_approve=False):
    """A project whose slow stages are replaced, so only the review steps are exercised."""
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="queued", auto_approve=auto_approve)
    seen = []
    script = script_with([2, 2])
    monkeypatch.setattr(explainer, "stage_script", lambda pid: explainer.write_script_file(pid, script) or script)
    monkeypatch.setattr(explainer, "stage_cast", lambda pid, sc: sc)
    monkeypatch.setattr(explainer, "stage_continuity", lambda pid, sc: sc)
    monkeypatch.setattr(explainer, "stage_cast_sheets", lambda pid, sc: seen.append("character sheets"))
    monkeypatch.setattr(explainer, "stage_preproduction", lambda pid, sc: {"score": 90, "passed": True})
    monkeypatch.setattr(explainer, "stage_images", lambda pid, sc: seen.append("images"))
    monkeypatch.setattr(explainer, "stage_check", lambda pid, sc: None)
    monkeypatch.setattr(explainer, "stage_voice", lambda pid, sc: seen.append("voice") or {"total": 1})

    def render(pid, script, timeline):
        seen.append("render")
        final = explainer.project_dir(pid) / "final.mp4"
        final.touch()
        return final, 60.0

    def package(pid, script, timeline, *, reuse_text=False):
        seen.append("package" if reuse_text else "package-text")
        explainer.metadata_path(explainer.project_dir(pid)).write_text("{}", encoding="utf-8")

    monkeypatch.setattr(explainer, "stage_render", render)
    monkeypatch.setattr(explainer, "stage_package", package)
    monkeypatch.setattr(explainer.production_quality, "final_qc", lambda *args: {"passed": True, "checks": []})
    return project_id, seen


def test_the_project_stops_for_an_approval_after_the_script_the_pictures_and_the_voice(workdir, monkeypatch):
    project_id, seen = _stubbed_project(workdir, monkeypatch)
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert (state["status"], state["gate"], seen) == ("awaiting_approval", "script", [])
    assert explainer.grant(project_id) == "script"
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert (state["status"], state["gate"], seen) == ("awaiting_approval", "images", ["character sheets", "images"])
    assert explainer.grant(project_id) == "images"
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert (state["status"], state["gate"], seen[-3:]) == ("awaiting_approval", "voice", ["character sheets", "images", "voice"])
    assert explainer.grant(project_id) == "voice"
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert state["status"] == "awaiting_approval" and state["gate"] == "final" and seen[-2:] == ["render", "package-text"]  # the YouTube text is written before the final review
    assert explainer.grant(project_id) == "final"
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert state["status"] == "completed" and state["gate"] is None and seen[-1] == "package"


def test_an_old_auto_approve_flag_cannot_skip_script_review(workdir, monkeypatch):
    project_id, seen = _stubbed_project(workdir, monkeypatch, auto_approve=True)
    explainer.run(project_id)
    state = explainer.read_state(project_id)
    assert (state["status"], state["gate"], state["auto_approve"], seen) == ("awaiting_approval", "script", False, [])


def test_an_older_project_that_already_approved_its_script_goes_on_to_the_pictures(workdir, monkeypatch):
    project_id, seen = _stubbed_project(workdir, monkeypatch)
    explainer.write_state(project_id, approved=True)
    explainer.run(project_id)
    assert explainer.read_state(project_id)["gate"] == "images" and seen == ["character sheets", "images"]


def test_a_new_picture_is_asked_for_with_a_different_look_and_your_own_picture_replaces_it(workdir):
    project_id = explainer.new_id()
    root = explainer.project_dir(project_id)
    (root / "images").mkdir(parents=True)
    explainer.write_script_file(project_id, script_with([2]))
    (root / "images" / explainer.image_name(2)).write_bytes(b"old")
    (root / "final.mp4").write_bytes(b"mp4")
    explainer.regenerate_picture(project_id, 2)
    beat = flat_beats(explainer.read_script(project_id))[1]
    assert beat["variant"] == 1 and not (root / "images" / explainer.image_name(2)).exists() and not (root / "final.mp4").exists()
    first = explainer.build_image_prompt({**beat, "variant": 0}, "a valley", "Bink")
    assert explainer.build_image_prompt(beat, "a valley", "Bink") != first and "different camera angle" in explainer.build_image_prompt(beat, "a valley", "Bink")
    with pytest.raises(IndexError):
        explainer.regenerate_picture(project_id, 9)
    import subprocess

    source = workdir / "mine.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:size=640x640", "-frames:v", "1", str(source)], check=True)
    explainer.upload_picture(project_id, 2, source.read_bytes())
    made = root / "images" / explainer.image_name(2)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(made)], capture_output=True, text=True)
    assert probe.stdout.strip() == "1920,1088"
    with pytest.raises(ValueError):
        explainer.upload_picture(project_id, 1, b"this is not a picture")


def test_one_voice_part_can_be_redone_without_touching_the_others(workdir):
    project_id = explainer.new_id()
    root = explainer.project_dir(project_id)
    (root / "audio").mkdir(parents=True)
    for name in ("block_001.wav", "block_001.json", "block_001.x108d.wav", "block_002.wav", "block_002.x95d.wav"):
        (root / "audio" / name).write_bytes(b"audio")
    explainer.write_state(project_id, id=project_id, voice_blocks=[{"index": 1, "file": "block_001.x108d.wav"}, {"index": 2, "file": "block_002.x95d.wav"}])
    assert explainer.voice_file(project_id, 2).name == "block_002.x95d.wav"
    explainer.redo_voice(project_id, 1)
    assert sorted(path.name for path in (root / "audio").iterdir()) == ["block_002.wav", "block_002.x95d.wav"]
    with pytest.raises(IndexError):
        explainer.redo_voice(project_id, 7)
    with pytest.raises(FileNotFoundError):
        explainer.voice_file(project_id, 1)


def test_final_review_can_go_back_to_voice_without_losing_good_takes(workdir):
    project_id = explainer.new_id()
    root = explainer.project_dir(project_id)
    (root / "audio").mkdir(parents=True)
    (root / "audio" / "block_001.wav").write_bytes(b"voice")
    (root / "final.mp4").write_bytes(b"video")
    (root / "thumbnail_1.jpg").write_bytes(b"thumb")
    explainer.write_state(project_id, id=project_id, status="awaiting_approval", gate="final", approved=True,
                          approved_gates=["script", "images", "voice"], final="final.mp4", duration=60,
                          voice_blocks=[{"index": 1, "file": "block_001.wav"}])

    state = explainer.rewind(project_id, "voice")

    assert state["status"] == "awaiting_approval" and state["gate"] == "voice"
    assert state["approved_gates"] == ["script", "images"] and state["auto_approve"] is False
    assert (root / "audio" / "block_001.wav").is_file()
    assert not (root / "final.mp4").exists() and not (root / "thumbnail_1.jpg").exists()


def test_going_back_to_script_clears_old_voice_but_keeps_pictures(workdir):
    project_id = explainer.new_id()
    root = explainer.project_dir(project_id)
    (root / "audio").mkdir(parents=True)
    (root / "images").mkdir()
    (root / "audio" / "block_001.wav").write_bytes(b"old words")
    (root / "audio" / "voice.wav").write_bytes(b"old voice")
    (root / "images" / "beat_001.jpg").write_bytes(b"picture")
    explainer.write_state(project_id, id=project_id, status="completed", approved=True,
                          approved_gates=["script", "images", "voice", "final"])

    state = explainer.rewind(project_id, "script")

    assert state["gate"] == "script" and state["approved_gates"] == [] and not state["approved"]
    assert state["voice_blocks"] == [] and not list((root / "audio").glob("block_*.*"))
    assert (root / "images" / "beat_001.jpg").is_file()


def test_a_thumbnail_idea_that_is_not_family_safe_is_replaced():
    from app.services.explainer_package import SAFE_SCENE, safe_scene

    assert safe_scene("two people kissing passionately in a bedroom, sexy", "Bink") == SAFE_SCENE and safe_scene("two people kissing passionately in a bedroom", "Bink") == SAFE_SCENE.format(character="Bink")
    assert safe_scene("cartoon couple about to share a sweet kiss with floating hearts", "Bink").startswith("cartoon couple")


def test_the_publishing_kit_is_cleaned_and_always_has_three_safe_thumbnails(monkeypatch):
    from app.services import explainer_package as pkg

    answer = {
        "titles": ["An overlong title " + "x" * 120, "Why Do Humans Kiss?"], "title_notes": ["too long", "question"], "description": "Hook line. More.", "hashtags": ["Kiss", "#Science fact", ""],
        "tags": ["kiss kyon karte hain"] + ["tag" + "y" * 40] * 30, "pinned_comment": "q?", "thumbnail_text": "",
        "thumbnails": [{"text": "Where did the first kiss begin?", "scene": "a topless person"}, {"text": "किस का सीक्रेट?", "scene": "Bink amazed at a heart"}],
        "upload_time": "Sunday 7 PM IST", "category": "Education", "shorts_ideas": ["a"], "strategy": "s",
    }
    import json as _json

    monkeypatch.setattr(pkg, "ask_json", lambda *args, **kwargs: _json.dumps(answer))
    meta = pkg.build_metadata(script_with([3]), "RESEARCH", "hi", "Bink", "0:00 Section 1")
    assert meta.titles == ["Why Do Humans Kiss?"] and meta.title_notes == ["question"]
    assert meta.hashtags == ["#Kiss", "#Sciencefact"] and meta.tags[0] == "kiss kyon karte hain" and sum(len(tag) + 1 for tag in meta.tags) <= 480
    assert len(meta.thumbnails) == 3 and meta.thumbnails[0].text == "Where did the first kiss begin?"
    assert not pkg.BANNED.search(" ".join(item.scene for item in meta.thumbnails))
    assert meta.description.endswith("0:00 Section 1") and meta.thumbnail_text == meta.thumbnails[0].text
    assert "STRATEGY" in pkg.render_text(meta) and "kiss kyon karte hain" in pkg.render_text(meta)


def test_thumbnail_text_is_split_sized_and_burned_into_a_1280x720_jpeg_under_2mb(tmp_path):
    import subprocess

    from app.services import explainer_package as pkg

    assert pkg.text_lines("किस का सीक्रेट") == ["किस का", "सीक्रेट"] and pkg.text_lines("Wow") == ["Wow"]
    assert "Dialogue" in pkg.thumbnail_ass("किस का सीक्रेट?") and "&H0000E5FF&" in pkg.thumbnail_ass("किस का सीक्रेट?")
    raw = tmp_path / "raw.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1344x768", "-frames:v", "1", str(raw)], check=True)
    out = tmp_path / "thumbnail_1.jpg"
    pkg.compose_thumbnail(raw, "किस का सीक्रेट?", out)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True)
    assert probe.stdout.strip() == "1280,720" and out.stat().st_size <= 2_000_000 and not out.with_suffix(".ass").exists()


def test_research_collects_search_ideas_and_the_most_viewed_long_videos(monkeypatch):
    from app.services import explainer_research as rs

    monkeypatch.setattr(rs, "autocomplete", lambda query: [query + " kyon", "kiss kyon karte hain"])
    ideas = rs.keyword_ideas(["kiss", "किस"])
    assert ideas[0] == "kiss" and "kiss kyon" in ideas and len(ideas) == len(set(idea.lower() for idea in ideas))

    class Reply:
        def __init__(self, data):
            self.status_code, self._data, self.text = 200, data, ""

        def json(self):
            return self._data

    def fake_get(url, params=None, timeout=None):
        if url.endswith("/search"):
            return Reply({"items": [{"id": {"videoId": "a"}}, {"id": {"videoId": "b"}}]})
        return Reply({"items": [
            {"id": "a", "snippet": {"title": "Long", "channelTitle": "C", "publishedAt": "2026-01-01T00:00:00Z", "tags": ["kiss", "science"]}, "statistics": {"viewCount": "900"}, "contentDetails": {"duration": "PT8M"}},
            {"id": "b", "snippet": {"title": "Short", "channelTitle": "C", "publishedAt": "2026-01-01T00:00:00Z", "tags": ["x"]}, "statistics": {"viewCount": "99999"}, "contentDetails": {"duration": "PT30S"}},
        ]})

    monkeypatch.setattr(rs.httpx, "get", fake_get)
    data = rs.research("key", {"title": "Why kiss", "title_hindi": ""}, "Why kiss? More.")
    assert [video["id"] for video in data["videos"]] == ["a"] and data["common_tags"][:2] == ["kiss", "science"] and not data["error"]
    assert "Long | 900" in rs.brief(data)
    assert "No YOUTUBE_API_KEY" in rs.research("", {"title": "Why kiss"}, "Why kiss?")["error"]


def test_a_failing_part_of_the_kit_is_reported_and_never_stops_the_video(workdir, monkeypatch):
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, topic="Why kiss?", status="running")
    monkeypatch.setattr(explainer, "research", lambda *args: (_ for _ in ()).throw(RuntimeError("quota")))
    monkeypatch.setattr(explainer, "build_metadata", lambda *args: (_ for _ in ()).throw(RuntimeError("model busy")))
    made = []
    monkeypatch.setattr(explainer, "make_thumbnails", lambda pid, sc, concepts, only=None: made.append(len(concepts)) or ["Cloudflare's free daily limit for pictures is used up"])
    explainer.stage_package(project_id, script_with([3]), {"beats": {n: {"start": float(n)} for n in range(1, 4)}})
    warnings = explainer.read_state(project_id)["package_warnings"]
    assert len(warnings) == 3 and "could not be done" in warnings[0] and "could not be written" in warnings[1] and made == [3]


def test_a_new_version_of_one_thumbnail_uses_a_different_pose(workdir):
    from app.services.explainer_package import ThumbConcept, thumbnail_prompt

    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id)
    (explainer.project_dir(project_id) / "thumbnail_2.jpg").write_bytes(b"old")
    explainer.regenerate_thumbnail(project_id, 2)
    assert explainer.read_state(project_id)["thumb_variants"] == {"2": 1} and not (explainer.project_dir(project_id) / "thumbnail_2.jpg").exists()
    concept = ThumbConcept(text="x", scene="Bink amazed")
    assert thumbnail_prompt(concept, "a valley", "Bink", 1) != thumbnail_prompt(concept, "a valley", "Bink", 0)


def test_the_voice_uses_only_the_best_model_unless_fallbacks_are_allowed(monkeypatch):
    config = app_config.get_config()
    monkeypatch.setattr(config, "explainer_tts_fallback", False)
    monkeypatch.setattr(config, "explainer_speaking_rate", 0.0)
    studio = explainer.voice_studio()
    assert studio.gemini_models == [config.gemini_tts_model] and studio.speaking_rate is None and studio.allow_edge_fallback is False
    monkeypatch.setattr(config, "explainer_tts_fallback", True)
    assert len(explainer.voice_studio().gemini_models) > 1


def test_voice_parts_that_exist_can_be_reviewed_while_the_rest_wait_for_the_daily_quota(workdir, monkeypatch):
    import wave

    project_id = explainer.new_id()
    root = explainer.project_dir(project_id)
    (root / "audio").mkdir(parents=True)
    explainer.write_state(project_id, id=project_id, status="running")
    script = script_with([4, 4])
    for section in script["sections"]:
        for item in section["beats"]:
            item["text"] = " ".join(["शब्द"] * 30)
    seen = []

    class Studio:
        def synthesize(self, block, folder):
            seen.append(block.delivery)
            if len(seen) > 1:
                raise VoicePaused("daily quota")
            path = folder / f"block_{block.index:03d}.x100d.wav"
            with wave.open(str(path), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(b"\x00\x00" * 8000)
            return {"wav": path, "duration": 1.0, "words": [], "engine": "gemini", "model": "best-model"}

    monkeypatch.setattr(explainer, "voice_studio", lambda: Studio())
    with pytest.raises(explainer.Paused) as paused:
        explainer.stage_voice(project_id, script)
    state = explainer.read_state(project_id)
    assert state["gate"] == "voice" and len(state["voice_blocks"]) == 1 and state["voice_blocks"][0]["model"] == "best-model"
    assert "1 of" in paused.value.message and "listened to below" in paused.value.message
    assert set(seen) == {explainer.EXPLAINER_DELIVERY}  # by default every take gets the same calm direction: no mood swings between parts


def test_the_script_writers_notes_become_a_few_clear_moods_without_the_cues_that_change_the_voice_tone():
    from app.services.voice_agent import is_whisper, pace_for

    moods = {explainer.mood_direction(note) for note in ["amazed, voice rising", "playful and teasing", "excited, energetic", "serious, low", "gentle, wise", "curious, warm storytelling", ""]}
    assert len(moods) == 6 and explainer.mood_direction("playful and teasing").startswith("playful")
    for direction in moods:
        assert not is_whisper(direction)  # no muffled whisper filter on an explainer
        assert 0.95 <= pace_for(direction, 1.05) <= 1.2  # only the small, intended nudges: never a drag


def test_the_voice_settings_the_user_approved_are_the_default_and_keep_finished_parts_valid(monkeypatch):
    from app.services.voice_agent import build_blocks

    config = app_config.get_config()
    assert config.explainer_voice_moods is False and config.explainer_voice_pace == 1.0 and config.explainer_speaking_rate == 0.0
    studio = explainer.voice_studio()
    assert studio.profiles["narrator"] == explainer.CALM_NARRATOR and studio.speed == config.voice_speed
    beats = [{"beat_number": n, "speaker": "narrator", "text": "शब्द " * 20, "delivery": explainer.EXPLAINER_DELIVERY, "pause_before": 0.0} for n in range(1, 9)]
    blocks = build_blocks(beats, split_on_mood=config.explainer_voice_moods, max_chars=config.explainer_voice_chars)
    assert len(blocks) > 1 and all(block.delivery == explainer.EXPLAINER_DELIVERY for block in blocks)


def test_second_pictures_are_each_used_once_without_repeating_the_wide(tmp_path):
    script = {**script_with([1, 1]), "second_pictures": True}
    beats = flat_beats(script)
    assert [slot for slot, _ in explainer.picture_slots(script, beats)] == [1, 1001, 2, 1002]
    assert [slot for slot, _ in explainer.picture_slots(script_with([1, 1]), beats)] == [1, 2]
    (tmp_path / explainer.image_name(1)).write_bytes(b"a")
    (tmp_path / explainer.image_name(1001)).write_bytes(b"b")
    timeline = {"total": 13.0, "beats": {1: {"start": 0.0, "end": 6.5}, 2: {"start": 6.5, "end": 13.0}}}
    shots = explainer.make_shots(beats, timeline, tmp_path)
    assert [s.image.name for s in shots[:2]] == [explainer.image_name(1), explainer.image_name(1001)] and all(s.zoom == 1.0 for s in shots[:2])
    assert shots[2].image.name == explainer.image_name(2) and shots[2].new_picture
    assert len(shots) == 3 and shots[2].zoom == 1.0 and not shots[2].punch_in


def test_dramatic_pauses_come_about_every_100_seconds_before_a_twist():
    from app.services.explainer_story import DRAMATIC_PAUSE, place_pauses
    sections = [{"beats": [{"text": "x", "impact": index == 2, "pause_before": 0.6 if index == 0 else 0.0} for index in range(15)]} for _ in range(3)]
    placed = place_pauses(sections)
    beats = [beat for section in sections for beat in section["beats"]]
    pauses = [index for index, beat in enumerate(beats) if beat["pause_before"] >= DRAMATIC_PAUSE]
    assert placed == len(pauses) >= 2 and all(index * 6.5 >= 35 for index in pauses) and max(pauses) < len(beats) - 2
    assert 17 in pauses  # the twist (impact beat) just after the 100-second mark is chosen rather than the first beat of the window


def test_music_swell_envelope_is_soft_and_only_inside_the_pause():
    from app.services.sound_design import swell_filter
    assert swell_filter([]) == ""
    text = swell_filter([(10.0, 12.0), (50.0, 52.0)])
    assert text.startswith(",volume=eval=frame") and text.count("min(1,") == 4 and "1+1.0*(max(" in text


def test_long_video_graphics_keep_fact_callouts_without_narration_subtitles(tmp_path):
    from app.services.video_editor import Shot, VideoEditor
    words = [{"text": f"w{i}", "start": i * 0.4, "end": i * 0.4 + 0.3, "roman": f"w{i}"} for i in range(8)]
    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    destination = tmp_path / "c.ass"
    editor.write_graphics("", "", [Shot(number=1, image=tmp_path / "a.jpg", start=0.0, duration=4.0, words=words, callout="Key fact")], destination, 1920, 1080)
    text = destination.read_text(encoding="utf-8-sig")
    assert "Style: Caption" not in text and ",Title,," not in text.split("[Events]")[1]
    assert "Key fact" in text and "w0" not in text and text.count("Dialogue:") == 1


def test_stock_beats_are_limited_to_a_quarter_never_adjacent_and_never_in_the_hook():
    from app.services.explainer_story import limit_stock
    beats = [{"text": "x", "media": "stock", "stock_query": "clouds"} for _ in range(20)]
    sections = [{"beats": beats}]
    kept = limit_stock(sections, enabled=True)
    marks = [i for i, b in enumerate(beats) if b["media"] == "stock"]
    assert kept == len(marks) == 5 and marks[0] >= 2 and all(b - a >= 2 for a, b in zip(marks, marks[1:]))
    assert all(b["stock_query"] == "" for b in beats if b["media"] == "image")
    assert limit_stock([{"beats": [{"media": "stock", "stock_query": "sky"}] * 6}], enabled=False) == 0


def test_a_stock_beat_needs_no_picture_and_plays_on_the_studio_tv(tmp_path):
    script = {**script_with([2]), "second_pictures": True}
    script["sections"][0]["beats"][1].update({"media": "stock", "stock_query": "old book"})
    beats = flat_beats(script)
    assert [slot for slot, _ in explainer.picture_slots(script, beats)] == [1, 1001]  # the stock beat has no pictures
    (tmp_path / "stock").mkdir()
    (tmp_path / "stock" / "beat_002.mp4").write_bytes(b"x")
    (tmp_path / "stock" / "beat_002.json").write_text('{"crop": "2560:1088:0:176", "user": "someone"}', encoding="utf-8")
    timeline = {"total": 13.0, "beats": {1: {"start": 0.0, "end": 6.5}, 2: {"start": 6.5, "end": 13.0}}}
    shots = explainer.make_shots(beats, timeline, tmp_path / "images")
    tv = [s for s in shots if s.video]
    assert len(tv) == 2 and all(s.pose and s.studio and s.video_crop == "2560:1088:0:176" and s.beat == 2 for s in tv)
    assert tv[1].video_start > tv[0].video_start and not any(s.video for s in shots if s.beat == 1)


def test_a_beat_without_a_clip_becomes_a_picture_beat(tmp_path, monkeypatch):
    script = script_with([2])
    script["sections"][0]["beats"][1].update({"media": "stock", "stock_query": "nothing findable"})
    monkeypatch.setattr(explainer, "project_dir", lambda project_id: tmp_path)
    monkeypatch.setattr(explainer, "write_state", lambda *a, **k: {})
    monkeypatch.setattr(explainer, "read_state", lambda project_id: {})
    monkeypatch.setattr(explainer, "write_script_file", lambda project_id, data: None)
    monkeypatch.setattr(explainer.stock_video, "fetch", lambda *a, **k: None)
    from app.config import AppConfig
    monkeypatch.setattr(explainer, "get_config", lambda: AppConfig(_env_file=None, pixabay_api_key="k", ffmpeg_executable="ffmpeg"))
    monkeypatch.setattr(explainer, "alternative_queries", lambda *_: [])
    result = explainer.stage_stock("p", script)
    beat = flat_beats(result)[1]
    assert beat["media"] == "image" and beat["stock_query"] == ""


def test_a_user_can_give_any_beat_a_real_clip_or_their_own_video(tmp_path, monkeypatch):
    script = script_with([2])
    saved = {}
    monkeypatch.setattr(explainer, "project_dir", lambda project_id: tmp_path)
    monkeypatch.setattr(explainer, "read_script", lambda project_id: script)
    monkeypatch.setattr(explainer, "write_script_file", lambda project_id, data: saved.update(script=data))
    from app.config import AppConfig
    monkeypatch.setattr(explainer, "get_config", lambda: AppConfig(_env_file=None, coverr_api_key="k", ffmpeg_executable="ffmpeg"))

    def fake_fetch(key, query, destination, seconds, ffmpeg="", skip=0, *, coverr_key=""):
        assert key == "" and coverr_key == "k"
        destination.write_bytes(b"clip")
        destination.with_suffix(".json").write_text('{"user": "someone", "page": "p", "file": "x"}', encoding="utf-8")
        return {"user": "someone"}

    monkeypatch.setattr(explainer.stock_video, "fetch", fake_fetch)
    explainer.use_stock_clip("p", 2, "  old   book ")
    beat = flat_beats(saved["script"])[1]
    assert beat["media"] == "stock" and beat["stock_query"] == "old book" and (tmp_path / "stock" / "beat_002.mp4").is_file()
    assert explainer.stock_info("p", 2)["user"] == "someone" and not list((tmp_path / "stock").glob("_new*"))
    monkeypatch.setattr(explainer.stock_video, "fetch", lambda *a, **k: None)
    with pytest.raises(ValueError, match="No good clip"):
        explainer.use_stock_clip("p", 1, "zzzz")
    assert flat_beats(saved["script"])[0].get("media") != "stock"  # a failed search changes nothing
    with pytest.raises(ValueError):
        explainer.use_stock_clip("p", 1, "   ")


def test_bink_is_taken_out_of_the_extra_beats_but_not_the_hook_or_a_reveal():
    from app.services.explainer_story import limit_bink
    beats = [{"text": "x", "bink": "points" if i % 2 == 0 else "none", "impact": i == 8} for i in range(20)]
    removed = limit_bink([{"beats": beats}], share=0.2)
    left = [i for i, b in enumerate(beats) if b["bink"] != "none"]
    assert removed == 6 and len(left) == 4 and 0 in left and 8 in left  # the hook and the big reveal keep him
    assert all(b - a >= 2 for a, b in zip(left, left[1:]))  # never in two beats in a row
    assert limit_bink([{"beats": [{"bink": "none"}] * 10}]) == 0


def test_bink_is_never_in_two_beats_in_a_row():
    from app.services.explainer_story import limit_bink
    beats = [{"text": "x", "bink": "waves"} for _ in range(5)]
    limit_bink([{"beats": beats}], share=1.0)
    assert [b["bink"] != "none" for b in beats] == [True, False, True, False, True]


def test_a_diagram_beat_needs_no_cartoon_picture_and_shows_on_the_tv(tmp_path):
    from app.services.explainer_story import limit_stock
    sections = [{"beats": [{"media": "diagram", "stock_query": "human heart"} if i == 3 else {"media": "image"} for i in range(8)]}]
    assert limit_stock(sections, enabled=False, diagrams=True) == 1 and sections[0]["beats"][3]["media"] == "diagram"
    assert limit_stock(sections, enabled=True, diagrams=False) == 0 and sections[0]["beats"][3]["media"] == "image"
    script = script_with([2])
    script["sections"][0]["beats"][1].update({"media": "diagram", "stock_query": "human heart"})
    beats = flat_beats(script)
    assert [slot for slot, _ in explainer.picture_slots(script, beats)] == [1]
    (tmp_path / "stock").mkdir()
    (tmp_path / "stock" / "beat_002.jpg").write_bytes(b"x")
    timeline = {"total": 13.0, "beats": {1: {"start": 0.0, "end": 6.5}, 2: {"start": 6.5, "end": 13.0}}}
    shots = explainer.make_shots(beats, timeline, tmp_path / "images")
    tv = [s for s in shots if s.video]
    assert tv and all(s.video.suffix == ".jpg" and s.video_start == 0.0 and s.pose for s in tv)


def test_the_key_fact_of_a_section_gets_a_resting_pause_after_it_and_a_label():
    from app.services.explainer_story import SHOW_PAUSE, place_show
    def section(n, label_at):
        return {"beats": [{"text": "x", "pause_before": 0.0, "show_label": "Key fact" if i == label_at else ""} for i in range(n)]}
    sections = [section(6, 2), section(10, 4), section(10, 5), section(8, 3)]
    placed = place_show(sections)
    assert sections[0]["beats"][2]["show_label"] == ""  # never in the hook section
    assert placed >= 2 and sections[1]["beats"][4]["show"] and sections[1]["beats"][5]["pause_before"] == SHOW_PAUSE
    labelled = [b for s in sections for b in s["beats"] if b["show_label"]]
    assert all(b["show"] for b in labelled)


def test_the_music_changes_with_the_mood_of_each_section(tmp_path):
    from app.services.sound_design import SoundDesigner
    import numpy as np
    designer = SoundDesigner("ffmpeg", tmp_path)  # no library: the composed music of each mood
    spans = [(0.0, 8.0, "calm"), (8.0, 16.0, "dark"), (16.0, 24.0, "dark")]
    music = designer._music("calm", 24.0, [9.0], [(10.0, 12.0)], 3, spans)
    assert len(music) == int(26.0 * 24000) or len(music) > 24 * 20000 and float(np.abs(music).max()) <= 0.98
    assert designer.last_tracks == []  # nothing from the library was used
    single = designer._music("calm", 24.0, [], [], 3, [(0.0, 24.0, "calm")])
    assert len(single) > 24 * 20000


def test_a_label_is_drawn_on_the_last_shot_of_a_show_beat(tmp_path):
    from app.services.video_editor import Shot, VideoEditor
    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    dest = tmp_path / "c.ass"
    editor.write_graphics("", "", [Shot(number=1, image=tmp_path / "a.jpg", start=0.0, duration=4.0, callout="4 chambers of the heart")], dest, 1920, 1080)
    text = dest.read_text(encoding="utf-8-sig")
    assert "Style: Callout," in text and ",Callout,,0,0,0,,4 chambers of the heart" in text


def test_long_videos_have_no_sound_effects_only_voice_and_music(tmp_path):
    import numpy as np
    from app.services.sound_design import SoundDesigner
    import wave
    voice = tmp_path / "v.wav"
    with wave.open(str(voice), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24000)
        handle.writeframes(b"\x01\x02" * 24000 * 6)
    designer = SoundDesigner("ffmpeg", tmp_path)
    work = tmp_path / "sfx"
    work.mkdir()
    designer.mix(voice, tmp_path / "mix.wav", duration=6.0, cuts=[2.0, 4.0], accents=[3.0], tense_spans=[], mood="epic", accent="boom", work_dir=work, seed=1, with_effects=False)
    with wave.open(str(work / "effects.wav"), "rb") as handle:
        data = np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)
    assert data.size > 0 and int(np.abs(data).max()) == 0  # the effects track is silent
    designer.mix(voice, tmp_path / "mix2.wav", duration=6.0, cuts=[2.0], accents=[3.0], tense_spans=[], mood="epic", accent="boom", work_dir=work, seed=1)
    with wave.open(str(work / "effects.wav"), "rb") as handle:
        assert int(np.abs(np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)).max()) > 0  # Shorts and the default still have them


def test_nothing_rings_at_the_end_when_the_voice_is_done():
    import numpy as np
    from app.services.music import render_sfx
    from app.services.synth import SR
    for mood in ("warm", "calm", "epic", "light", "dark", "horror"):
        out = render_sfx(mood, "chime", 60.0, [], [], seed=3)  # no cuts and no big reveals: nothing at all
        assert float(np.abs(out).max()) == 0.0, mood


def test_attraction_videos_get_a_dark_grown_up_thumbnail_that_stays_ad_safe():
    from app.services.explainer_package import BANNED, NOIR_SCENE, NOIR_STYLE, ThumbConcept, is_mature, thumbnail_prompt
    assert is_mature({"title": "Hum kisi ki taraf attract kyun hote hain?"})
    assert not is_mature({"title": "Black hole kya hota hai?"})
    concept = ThumbConcept(text="NOT YOUR CHOICE", scene="Bink facing a glowing brain")
    assert "film noir" in thumbnail_prompt(concept, "a valley", "Bink", noir=True)
    assert "film noir" not in thumbnail_prompt(concept, "a valley", "Bink")
    assert not BANNED.search(NOIR_SCENE) and "no lips" in NOIR_STYLE


def test_thumbnail_words_are_facts_of_the_video_not_empty_secrets_and_never_repeat():
    from app.services.explainer_package import ROOM, ThumbConcept, fresh_texts, key_visuals, subject_scene, text_lines

    script = {"title": "How the heart works", "sections": [{"beats": [{"text": "a", "show_label": "4 chambers of the heart", "image_prompt": "a heart cut open"}, {"text": "b", "show_label": "1 lakh beats a day"}]}]}
    made = fresh_texts([ThumbConcept(text="Dil ka Secret!", scene="x"), ThumbConcept(text="Dil ka Secret!", scene="x"), ThumbConcept(text="Hidden Tricks", scene="x")], script)
    assert [c.text for c in made][:2] == ["4 chambers heart", "1 lakh beats day"] and made[2].text == "Hidden Tricks"  # filler words go first so a phrase is never cut off; only two facts exist, so the last one stays
    kept = fresh_texts([ThumbConcept(text="4 CHAMBERS, 1 PUMP", scene="x")], script)
    assert kept[0].text == "4 CHAMBERS, 1 PUMP"  # a real claim is kept as it is
    assert "KEY FACTS" in key_visuals(script) and "4 chambers of the heart" in key_visuals(script) and "a heart cut open" in key_visuals(script)
    assert ROOM.search("a cozy living-room with a TV") and not ROOM.search("a glowing human heart cut open inside a chest")
    assert "How the heart works" in subject_scene(script, "Bink", 0) and subject_scene(script, "Bink", 0) != subject_scene(script, "Bink", 1)
    assert text_lines("1 LAKH BAAR / DIN") == ["1 LAKH", "BAAR DIN"]  # a lone slash is not a word


def test_the_thumbnail_shows_the_videos_subject_and_has_no_mascot():
    from app.services.explainer_package import NOIR_SCENE, SAFE_SCENE, THUMB_STYLE, ThumbConcept, fallback_concepts, thumbnail_prompt

    prompt = thumbnail_prompt(ThumbConcept(text="4 CHAMBERS", scene="a glowing human heart cut open"), "a living room", "Bink", 0)
    assert "glowing human heart cut open" in prompt and "no mascot" in THUMB_STYLE.lower() and "living room" not in prompt.split("The idea:")[1] and "reference" not in prompt
    assert "{character}" not in SAFE_SCENE and "{character}" not in NOIR_SCENE
    assert not any("Bink" in c.scene for c in fallback_concepts({"title": "How the heart works", "sections": []}, "Bink"))


def test_remaking_the_kit_keeps_the_video_and_says_step_by_step_what_it_does(tmp_path, monkeypatch):
    from app import config

    monkeypatch.setattr(config.get_config(), "explainer_output_dir", tmp_path)
    explainer.project_dir("2026-11-15_001").mkdir(parents=True)
    explainer.write_state("2026-11-15_001", id="2026-11-15_001", status="completed", final="final.mp4", progress=100)
    seen = []

    def fake_package(project_id, script, timeline, only=None):
        explainer.kit_note(project_id, "Thumbnail 2: drawing the picture", 98)
        seen.append(explainer.read_state(project_id))
        explainer.kit_note(project_id, "Thumbnail 2 is ready")

    monkeypatch.setattr(explainer, "stage_package", fake_package)
    monkeypatch.setattr(explainer, "read_script", lambda project_id: {})
    monkeypatch.setattr(explainer, "load_timeline", lambda project_id: {})
    explainer.run_package("2026-11-15_001", [2])
    during, after = seen[0], explainer.read_state("2026-11-15_001")
    assert during["kit_busy"] is True and during["status"] == "running" and during["final"] == "final.mp4" and during["message"] == "Thumbnail 2: drawing the picture"
    assert [line["text"] for line in during["kit_log"]] == ["Remaking the thumbnails", "Thumbnail 2: drawing the picture"]
    assert after["kit_busy"] is False and after["status"] == "completed" and [line["text"] for line in after["kit_log"]][-1] == "Thumbnail 2 is ready"
    for number in range(30):  # the log keeps only the last lines
        explainer.kit_note("2026-11-15_001", f"line {number}")
    assert len(explainer.read_state("2026-11-15_001")["kit_log"]) == 12


def test_every_thumbnail_has_its_own_design_and_the_words_get_a_display_font_on_the_darker_side(tmp_path):
    from app.services.explainer_package import EMOTIONS, FONTS, LAYOUTS, ThumbConcept, design_of, norm, text_lines, text_shade, thumbnail_ass

    plain = [design_of(ThumbConcept(text="x", scene="y"), index) for index in range(3)]
    assert len({d["layout"] for d in plain}) == 3 and len({d["font"] for d in plain}) == 3  # three ideas never look the same
    chosen = design_of(ThumbConcept(text="x", scene="y", emotion="danger", layout="subject_left", font="clean", accent="red"), 0)
    assert chosen == {"emotion": "danger", "layout": "subject_left", "font": "clean", "accent": "red", "style": "box"}
    assert len({design_of(ThumbConcept(text="x", scene="y"), index)["style"] for index in range(3)}) == 3  # the words are drawn differently on each idea
    assert design_of(ThumbConcept(text="x", scene="y", emotion="nonsense", layout="nowhere"), 1)["layout"] in LAYOUTS and design_of(ThumbConcept(text="x", scene="y", emotion="shock"), 0)["accent"] == "yellow"
    moved = design_of(ThumbConcept(text="x", scene="y", layout="subject_right", font="impact"), 0, variant=1)
    assert moved["layout"] != "subject_right" and moved["font"] != "impact"  # a new version looks different
    assert norm("Subject Right", LAYOUTS) == "subject_right" and norm("sad", EMOTIONS) == "" and norm("IMPACT", FONTS) == "impact"
    assert text_lines("4 CHAMBERS, 1 PUMP") == ["4 CHAMBERS,", "1 PUMP"] and text_lines("MUSIC KA JANAM", across=True) == ["MUSIC KA JANAM"] and len(text_lines("EXTRAORDINARY PALAEONTOLOGICAL DISCOVERIES TODAY", across=True)) == 2
    left = thumbnail_ass("4 CHAMBERS, 1 PUMP", {"font": "impact", "accent": "cyan"}, "left")
    assert "Style: T,Anton," in left and "Alignment" in left and ",4,52," in left and "&H00FFDC00&" in left and left.count("Dialogue:") == 2  # a halo and the words, the number line in the accent colour
    assert "Style: T,Khand," in thumbnail_ass("दिल की ताल", {"font": "impact"}, "right") and "Style: T,Rozha One," in thumbnail_ass("दिल की ताल", {"font": "drama"}, "right")
    assert "Style: T,Bangers," in thumbnail_ass("WOW", {"font": "comic", "style": "tilt"}, "left") and "frz4" in thumbnail_ass("WOW", {"font": "comic", "style": "tilt"}, "left")
    boxed = thumbnail_ass("4 CHAMBERS, 1 PUMP", {"font": "block", "accent": "yellow", "style": "box"}, "left")
    assert "Style: B,Bungee," in boxed and ",3," in boxed.split("Style: B,")[1] and boxed.count("Dialogue:") == 3  # the key line in a coloured box and ",6,40,52," in thumbnail_ass("दिल की ताल", {"font": "impact"}, "right")
    assert "X/(W" in text_shade("left") and "(W-X)" in text_shade("right") and "Y/(H" in text_shade("top") and "(H-Y)" in text_shade("bottom")


def test_a_long_video_can_be_cancelled_while_it_works_and_then_continued_or_deleted(workdir):
    pid = explainer.new_id()
    explainer.project_dir(pid).mkdir()
    explainer.write_state(pid, id=pid, title="T", status="running", message="Making pictures")
    (explainer.project_dir(pid) / "img.png").write_bytes(b"x")
    with explainer._state_lock:
        explainer._running.add(pid)  # a job is working on it
    try:
        assert explainer.cancel(pid)["message"].startswith("Cancelling")
        with pytest.raises(explainer.Cancelled):  # the working job's next progress report stops it
            explainer.write_state(pid, progress=50)
        with pytest.raises(ValueError):  # a working project cannot be deleted
            explainer.delete(pid)
        explainer._cancelling.discard(pid)
        explainer.write_state(pid, status="cancelled")
    finally:
        with explainer._state_lock:
            explainer._running.discard(pid)
    assert explainer.read_state(pid)["status"] == "cancelled" and (explainer.project_dir(pid) / "img.png").is_file()  # nothing made is lost
    explainer.delete(pid)
    assert not explainer.project_dir(pid).exists()


def test_cancelling_a_waiting_long_video_marks_it_cancelled_at_once(workdir):
    pid = explainer.new_id()
    explainer.project_dir(pid).mkdir()
    explainer.write_state(pid, id=pid, title="T", status="awaiting_approval", gate="script")
    assert explainer.cancel(pid)["status"] == "cancelled"
    assert explainer.cancel(pid)["status"] == "cancelled"


def test_worn_out_titles_are_asked_again_and_never_kept(monkeypatch):
    from app.services import explainer_package as pkg
    import json as _json

    def answer(titles):
        return {"titles": titles, "title_notes": [f"n{i}" for i in range(len(titles))], "description": "Hook line.", "hashtags": ["#a"], "tags": ["kiss"], "pinned_comment": "q?",
                "thumbnail_text": "", "thumbnails": [], "upload_time": "", "category": "", "shorts_ideas": [], "strategy": ""}

    worn = ["Insaan Kiss Kyun Karte Hain? Sach jaan kar hairan ho jaoge!", "Kiss ka Raaz", "5 Amazing Secrets of Kissing", "Kiss Kyun? Shocking Truth", "Kiss: 10,000 Saal Purani Wajah"]
    fresh = ["Insaan Kiss Kyun Karte Hain? 10,000 Saal Purani Wajah", "Kiss Kyun Karte Hain? Maa Se Shuru Hui Aadat", "Why Do Humans Kiss? The 90% Rule"]
    calls = []

    def ask(*args, **kwargs):
        if "search keywords" in args[2]:  # the Hindi tag top-up is another call
            return _json.dumps({"keywords": []})
        calls.append(args[2])
        return _json.dumps(answer(worn if len(calls) == 1 else fresh))

    monkeypatch.setattr(pkg, "ask_json", ask)
    meta = pkg.build_metadata(script_with([3]), "RESEARCH", "hi", "Bink", "0:00 Section 1")
    assert len(calls) == 2 and "banned worn-out phrases" in calls[1]
    assert meta.titles == fresh and meta.title_notes == ["n0", "n1", "n2"]


def test_a_single_worn_out_title_is_dropped_without_asking_again(monkeypatch):
    from app.services import explainer_package as pkg
    import json as _json

    titles = ["Insaan Kiss Kyun Karte Hain? 10,000 Saal Purani Wajah", "Kiss Kyun? Sach jaan kar hairan ho jaoge", "Kiss Kyun Karte Hain? Maa Se Shuru", "Why Do Humans Kiss?"]
    calls = []
    monkeypatch.setattr(pkg, "ask_json", lambda *args, **kwargs: _json.dumps({"keywords": []}) if "search keywords" in args[2] else calls.append(1) or _json.dumps({"titles": titles, "title_notes": ["a", "b", "c", "d"], "description": "x", "hashtags": [], "tags": [],
                                                                                                   "pinned_comment": "", "thumbnail_text": "", "thumbnails": [], "upload_time": "", "category": "", "shorts_ideas": [], "strategy": ""}))
    meta = pkg.build_metadata(script_with([3]), "RESEARCH", "hi", "Bink", "0:00 Section 1")
    assert len(calls) == 1 and len(meta.titles) == 3 and not any("hairan" in title for title in meta.titles) and meta.title_notes == ["a", "c", "d"]


def test_the_writers_are_told_to_keep_plain_words_and_a_direct_hook():
    from app.services import production_quality

    assert "PLAIN WORDS" in explainer_story.SECTION_SYSTEM and "HOOK:" in explainer_story.SECTION_SYSTEM
    assert "first 30 seconds" in production_quality.QUALITY_PROMPT and "plain words" in production_quality.QUALITY_PROMPT
    system = explainer_story.SECTION_SYSTEM.format(character="Bink", language_rules="r", facts="f", low=9, high=14, beat_seconds="6-7", setting="s", picture_rules="p")
    assert "एसए नोड" in system


def test_thumbnail_words_stay_short_without_cutting_a_short_phrase():
    from app.services.explainer_package import thumb_words

    assert thumb_words("4 CHAMBERS, 1 PUMP") == "4 CHAMBERS, 1 PUMP"
    assert thumb_words("one two three four five six") == "one two three"
    assert thumb_words("HIROSHIMA SE NAGASAKI TAK") == "HIROSHIMA SE NAGASAKI"


def test_a_thumbnail_shows_the_person_of_the_story_from_their_sheet(tmp_path):
    from app.services import cast as casting
    from app.services.explainer_package import ThumbConcept, key_visuals, thumbnail_prompt

    person = {"id": "tsutomu_yamaguchi", "name": "Tsutomu Yamaguchi", "spoken_name": "यामागुची", "gender": "male", "age": "adult", "look": "Japanese engineer, grey shirt", "beats": [1]}
    script = {**script_with([3]), "cast": {"people": [person], "lines": {}}}
    sheet = casting.sheet_path(tmp_path, person)
    sheet.parent.mkdir(parents=True)
    sheet.write_bytes(b"jpg")
    assert explainer.thumbnail_people(script, tmp_path, "Yamaguchi's shocked face, a white flash behind") == [person]
    assert explainer.thumbnail_people(script, tmp_path, "a mushroom cloud over a city") == []
    assert "PEOPLE OF THE STORY" in key_visuals(script) and "Japanese engineer" in key_visuals(script)
    prompt = thumbnail_prompt(ThumbConcept(text="DO BAAR", scene="Yamaguchi's shocked face"), "Japan", "look", people=casting.prompt_part([person], True))
    assert "ONE focal point" in prompt and "Japanese engineer" in prompt and "postage stamp" in prompt


def test_the_publishing_text_is_written_before_the_final_review_and_not_written_twice(workdir, monkeypatch):
    from app.services.explainer_package import LongMetadata

    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="running", format="long")
    calls = []
    meta = LongMetadata.model_validate({"titles": ["A title"], "description": "A description", "tags": ["a"], "hashtags": ["#a"]})
    monkeypatch.setattr(explainer, "research", lambda *a, **k: calls.append("research") or {"seeds": [], "suggestions": [], "videos": [], "common_tags": [], "error": ""})
    monkeypatch.setattr(explainer, "build_metadata", lambda *a, **k: calls.append("text") or meta)
    monkeypatch.setattr(explainer, "make_thumbnails", lambda *a, **k: calls.append("thumbs") or [])
    monkeypatch.setattr(explainer, "chapters", lambda *a, **k: "0:00 Start")
    script = script_with([2])
    explainer.stage_package(project_id, script, {"beats": {}}, text_only=True)
    assert calls == ["research", "text"] and explainer.metadata_path(explainer.project_dir(project_id)).is_file()  # shown on the Publish tab, no thumbnails yet
    explainer.stage_package(project_id, script, {"beats": {}}, reuse_text=True)
    assert calls == ["research", "text", "thumbs"]  # approval makes only the thumbnails; the text is kept


def test_a_thumbnails_only_remake_does_not_hide_that_the_publishing_text_is_missing(workdir, monkeypatch):
    project_id = explainer.new_id()
    explainer.project_dir(project_id).mkdir()
    explainer.write_state(project_id, id=project_id, status="running", format="long", package_warnings=["The title, description and tags could not be written (quota). Press 'Remake the publishing kit' to try again."])
    monkeypatch.setattr(explainer, "make_thumbnails", lambda *a, **k: [])
    explainer.stage_package(project_id, script_with([2]), {"beats": {}}, [1])
    assert any("could not be written" in w for w in explainer.read_state(project_id)["package_warnings"])
