"""The strict picture check (beat by beat, with reference sheets, two opinions, never silently skipped) and the recurring objects of a story."""
import json

import pytest
from PIL import Image

from app import config as app_config
from app.services import explainer, objects, picture_check, script_import

FFMPEG = "unavailable-ffmpeg"  # Picture checks must work without a video encoder.


def make_picture(path, colour="red", size="1344x768"):
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = (int(value) for value in size.split("x"))
    with Image.new("RGB", (width, height), colour) as image:
        image.save(path)


def test_a_beat_is_checked_big_with_its_reference_sheets(tmp_path):
    for name in ("beat_001.jpg", "beat_1001.jpg"):
        make_picture(tmp_path / "images" / name)
    make_picture(tmp_path / "bink.png", "white", "1344x768")
    out = tmp_path / "sheet.jpg"
    picture_check.beat_sheet(FFMPEG, app_config.get_config().fonts_dir, [tmp_path / "images" / "beat_001.jpg", tmp_path / "images" / "beat_1001.jpg"],
                             [picture_check.Reference("BINK", tmp_path / "bink.png")], out)
    with Image.open(out) as image:
        assert image.size == (1536, 432 + 260)  # two big pictures side by side, the reference strip below


def test_the_strict_answer_is_read_and_a_vague_not_ok_still_counts():
    assert picture_check._parse_strict('{"A": {"ok": true, "problems": []}, "B": {"ok": false, "problems": ["two mascots"]}}', 2) == {"A": [], "B": ["two mascots"]}
    assert picture_check._parse_strict('{"A": {"ok": false}}', 1) == {"A": ["looks wrong"]}
    with pytest.raises(RuntimeError):
        picture_check._parse_strict('{"A": {"ok": true}}', 2)  # picture B was not judged


def item(n):
    return picture_check.BeatItem(names=[f"beat_{n:03d}.jpg", f"beat_{1000 + n}.jpg"], expected="a scene")


def test_one_look_by_one_checker_is_enough(tmp_path, monkeypatch):
    for name in ("beat_001.jpg", "beat_1001.jpg"):
        make_picture(tmp_path / "images" / name)
    asked = []
    monkeypatch.setattr(picture_check, "ask_gemini", lambda *a: asked.append("gemini") or {"A": ["two mascots"], "B": []})
    monkeypatch.setattr(picture_check, "ask_groq", lambda *a: asked.append("groq") or {"A": [], "B": []})
    result = picture_check.judge_beat(item(1), tmp_path, FFMPEG, app_config.get_config().fonts_dir, "k", "m", "g", "gm")
    assert result == {"beat_001.jpg": "two mascots", "beat_1001.jpg": ""} and asked == ["gemini"]  # Groq is asked only when Gemini cannot answer

    def busy(*a):
        asked.append("gemini")
        raise RuntimeError("busy")

    asked.clear()
    monkeypatch.setattr(picture_check, "ask_gemini", busy)
    assert picture_check.judge_beat(item(1), tmp_path, FFMPEG, app_config.get_config().fonts_dir, "k", "m", "g", "gm") == {"beat_001.jpg": "", "beat_1001.jpg": ""}
    assert asked == ["gemini", "groq"]


def test_a_bad_picture_is_made_again_twice_then_flagged_and_its_problem_is_remembered(tmp_path, monkeypatch):
    for name in ("beat_001.jpg", "beat_1001.jpg"):
        make_picture(tmp_path / "images" / name)
    monkeypatch.setattr(picture_check, "judge_beat", lambda *a, **k: {"beat_001.jpg": "two mascots", "beat_1001.jpg": ""})
    for expected_redo in (["beat_001.jpg"], ["beat_001.jpg"], []):
        redo, flagged, finished = picture_check.review_strict(tmp_path, [item(1)], FFMPEG, app_config.get_config().fonts_dir, "k", "m", max_retries=2)
        assert redo == expected_redo and finished
    assert flagged == ["beat_001.jpg"] and picture_check.last_problems(tmp_path)["beat_001.jpg"] == "two mascots"


def test_when_nobody_can_check_the_project_waits_instead_of_going_on(tmp_path, monkeypatch):
    for n in (1, 2):
        for name in (f"beat_{n:03d}.jpg", f"beat_{1000 + n}.jpg"):
            make_picture(tmp_path / "images" / name)
    calls = []

    def judge(it, *a, **k):
        calls.append(it.names[0])
        if len(calls) > 1:
            raise picture_check.CheckUnavailable("busy")
        return {"beat_001.jpg": "two mascots", "beat_1001.jpg": ""}

    monkeypatch.setattr(picture_check, "judge_beat", judge)
    redo, flagged, finished = picture_check.review_strict(tmp_path, [item(1), item(2)], FFMPEG, app_config.get_config().fonts_dir, "k", "m")
    assert not finished and redo == ["beat_001.jpg"]  # what was found before the checkers got busy is still made again
    saved = json.loads((tmp_path / "check.json").read_text(encoding="utf-8"))["results"]
    assert set(saved) == {"beat_1001.jpg"}  # beat 2 is checked on the next try


def test_objects_are_written_in_the_script_with_a_real_photo():
    text = """TITLE: Voyager
FORMAT: long
OBJECTS:
- वॉयजर = Voyager 1 | spacecraft | a large white dish antenna on a ten-sided silver body, a long thin boom | photo: nasa:PIA14111
CHARACTERS:
- टॉम = Tom | male | adult | a farmer
## One
""" + "\n".join(["वॉयजर अब बहुत दूर है, और ये बात सच में हैरान करती है।"] * 10)
    parsed = script_import.parse(text)
    assert parsed["objects"] == [{"name": "Voyager 1", "spoken_name": "वॉयजर", "kind": "spacecraft", "look": "a large white dish antenna on a ten-sided silver body, a long thin boom",
                                  "photo": "nasa:PIA14111", "id": "voyager_1"}]
    assert [person["name"] for person in parsed["characters"]] == ["Tom"]
    assert objects.photo_url("nasa:PIA14111") == "https://images-assets.nasa.gov/image/PIA14111/PIA14111~orig.jpg"


def test_an_object_is_sent_only_with_pictures_that_show_it():
    voyager = {"id": "voyager_1", "name": "Voyager 1", "spoken_name": "वॉयजर", "kind": "spacecraft", "look": "white dish"}
    script = {"objects": [voyager]}
    assert objects.objects_in_picture(script, {"image_prompt": "Voyager drifting past Jupiter", "text": ""}) == [voyager]
    assert objects.objects_in_picture(script, {"image_prompt": "the old spacecraft in deep space", "text": "वॉयजर अब दूर है"}) == [voyager]
    assert objects.objects_in_picture(script, {"image_prompt": "a cricket ball flying off a bat", "text": "जैसे गेंद बल्ले से"}) == []
    assert "never invent another design" in objects.prompt_part([voyager], True)


def test_the_picture_is_told_its_last_mistakes_and_bink_comes_from_his_sheet():
    beat = {"image_prompt": "a control room", "bink": "points at the screen"}
    prompt = explainer.build_image_prompt(beat, "space", "Bink look", bink_sheet=True, avoid="two mascots; a planet drawn twice")
    assert "exactly ONCE" in prompt and "orange overshirt" in prompt and "two mascots; a planet drawn twice" in prompt
    alone = explainer.build_image_prompt({"image_prompt": "Jupiter", "bink": "none"}, "space", "Bink look", bink_sheet=True)
    assert "mascot must NOT appear" in alone
    old = explainer.build_image_prompt({"image_prompt": "Jupiter", "bink": "none"}, "space", "Bink look")
    assert "mascot must NOT appear" not in old  # older projects keep their prompts


def test_new_projects_use_the_strict_check(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    state = explainer.create("Why is Voyager so far away?", 6)
    assert state["strict_pictures"] is True



def test_a_busy_checker_is_asked_again_before_it_counts_as_down(monkeypatch):
    import httpx
    answers = [httpx.Response(503, text="busy"), httpx.Response(429, text="limit", headers={"retry-after": "1"}), httpx.Response(200, json={"ok": 1})]
    waits = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: answers.pop(0))
    monkeypatch.setattr("time.sleep", lambda seconds: waits.append(seconds))
    assert picture_check._post("u", {}, {}, "Gemini").status_code == 200 and len(waits) == 2
    answers[:] = [httpx.Response(400, text="bad")]
    with pytest.raises(RuntimeError):
        picture_check._post("u", {}, {}, "Gemini")  # a real error is not asked again


def test_the_checker_compares_bink_with_his_true_reference_and_ignores_small_pose_differences():
    assert "When in doubt the picture is ok" in picture_check.STRICT_PROMPT and "CLEAR mistakes only" in picture_check.STRICT_PROMPT


def test_bink_gets_the_pose_the_scene_asks_for(tmp_path, monkeypatch):
    config = app_config.get_config()
    poses = tmp_path / "poses"
    poses.mkdir()
    for name in ("sitting", "surprised", "floating"):
        make_picture(poses / f"{name}.png", "white", "64x64")
    clean = tmp_path / "clean.png"
    make_picture(clean, "white", "64x64")
    monkeypatch.setattr(config, "explainer_character_poses", poses)
    monkeypatch.setattr(config, "explainer_character_clean", clean)
    assert explainer.bink_pose("sits on a rock watching the stars") == poses / "sitting.png"
    assert explainer.bink_pose("gasps with wide eyes at the volcano") == poses / "surprised.png"
    assert explainer.bink_pose("floats beside the antenna") == poses / "floating.png"
    assert explainer.bink_pose("points at the screen") == clean  # pointing is his clean picture
    assert explainer.bink_pose("runs after the probe") == clean  # a pose that is not drawn yet falls back to the clean picture


def test_a_used_up_daily_quota_is_not_asked_again(monkeypatch):
    import httpx
    picture_check._down_until.clear()
    calls = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: calls.append(1) or httpx.Response(429, text='{"error": {"message": "You exceeded your current quota"}}'))
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="no quota left"):
            picture_check._post("u", {}, {}, "Gemini")
    assert len(calls) == 1  # the second question is not even sent
    picture_check._down_until.clear()


def test_groq_questions_are_spaced_under_its_per_minute_limit(monkeypatch):
    import httpx
    picture_check._last_call.clear()
    waits = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={}))
    monkeypatch.setattr("time.sleep", lambda seconds: waits.append(seconds))
    picture_check._post("u", {}, {}, "Groq")
    picture_check._post("u", {}, {}, "Groq")
    assert len(waits) == 1 and waits[0] > 20
    picture_check._last_call.clear()


def test_a_bad_picture_is_removed_as_soon_as_it_is_judged(tmp_path, monkeypatch):
    for n in (1, 2):
        for name in (f"beat_{n:03d}.jpg", f"beat_{1000 + n}.jpg"):
            make_picture(tmp_path / "images" / name)
    calls = []

    def judge(it, *a, **k):
        calls.append(it.names[0])
        if len(calls) > 1:
            raise picture_check.CheckUnavailable("busy")
        return {"beat_001.jpg": "two mascots", "beat_1001.jpg": ""}

    removed = []
    monkeypatch.setattr(picture_check, "judge_beat", judge)
    redo, _, finished = picture_check.review_strict(tmp_path, [item(1), item(2)], FFMPEG, app_config.get_config().fonts_dir, "k", "m", on_redo=removed.extend)
    assert removed == ["beat_001.jpg"] and not finished  # removed before the checker got busy, so a restart makes it again first


def test_groq_waits_only_when_its_minute_allowance_is_nearly_used():
    import httpx
    picture_check._last_call.clear()
    picture_check._remember_limits("Groq", httpx.Response(200, headers={"x-ratelimit-remaining-tokens": "6000", "x-ratelimit-reset-tokens": "5s"}))
    assert picture_check._last_call["Groq"] == 0.0
    picture_check._remember_limits("Groq", httpx.Response(200, headers={"x-ratelimit-remaining-tokens": "900", "x-ratelimit-reset-tokens": "1m2.5s"}))
    import time
    assert 60 < picture_check._last_call["Groq"] - time.monotonic() < 65
    assert picture_check._seconds("120ms") == 0.12
    picture_check._last_call.clear()


def _require_script(project_id: str) -> dict:
    """Read a project's script in tests where it must already exist."""
    loaded = explainer.read_script(project_id)
    assert loaded is not None
    return loaded


def test_a_group_of_beats_is_finished_before_the_next_and_never_checked_again(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    state = explainer.create_import("TITLE: x\n## One\n" + "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है।\n" * 12)
    pid = state["id"]
    root = explainer.project_dir(pid)
    script = {"title": "x", "setting": "s", "second_pictures": True, "sections": [{"heading": "h", "beats": [
        {"text": "a", "image_prompt": "one", "bink": "none", "impact": False, "pause_before": 0.0},
        {"text": "b", "image_prompt": "two", "bink": "none", "impact": False, "pause_before": 0.0}]}]}
    explainer.write_script_file(pid, script)
    for name in ("beat_001.jpg", "beat_1001.jpg", "beat_002.jpg", "beat_1002.jpg"):
        make_picture(root / "images" / name)
    log = []
    verdicts = {"beat_001.jpg": ["two mascots", ""], "beat_002.jpg": [""]}

    def judge(it, *a, **k):
        log.append(("check", it.names[0]))
        problem = verdicts[it.names[0]].pop(0)
        return {it.names[0]: problem, it.names[1]: ""}

    def make(project_id, script):
        for name in ("beat_001.jpg", "beat_1001.jpg", "beat_002.jpg", "beat_1002.jpg"):
            if not (root / "images" / name).is_file():
                log.append(("make", name))
                make_picture(root / "images" / name)

    monkeypatch.setattr(picture_check, "judge_beat", judge)
    monkeypatch.setattr(explainer, "stage_images", make)
    monkeypatch.setattr(explainer, "check_real", lambda project_id, script: [])
    explainer.strict_check(pid, _require_script(pid))
    assert sorted(log[:2]) == [("check", "beat_001.jpg"), ("check", "beat_002.jpg")]  # the group is checked together
    assert log[2:] == [("make", "beat_001.jpg"), ("make", "beat_1001.jpg"), ("check", "beat_001.jpg")]  # only the bad beat is made and checked again
    log.clear()
    explainer.strict_check(pid, _require_script(pid))
    assert log == []  # every beat passed: nothing is looked at again



def test_a_busy_gemini_model_is_skipped_at_once_for_the_next_one(tmp_path, monkeypatch):
    import httpx
    picture_check._down_until.clear()
    for name in ("beat_001.jpg", "beat_1001.jpg"):
        make_picture(tmp_path / "images" / name)
    asked = []

    def post(url, **kwargs):
        model = url.split("/models/")[1].split(":")[0]
        asked.append(model)
        if model == "busy-model":
            return httpx.Response(503, text="high demand")
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"A": {"ok": true, "problems": []}, "B": {"ok": true, "problems": []}}'}]}}]})

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr("time.sleep", lambda seconds: (_ for _ in ()).throw(AssertionError("must not wait")))
    for _ in range(2):
        assert picture_check.judge_beat(item(1), tmp_path, FFMPEG, app_config.get_config().fonts_dir, "k", "busy-model,quick-model", "", "") == {"beat_001.jpg": "", "beat_1001.jpg": ""}
    assert asked == ["busy-model", "quick-model", "quick-model"]  # the busy model is not asked again for a while
    picture_check._down_until.clear()



def test_only_clear_mistakes_make_a_picture_again():
    for problem in ("two mascots", "readable written words", "a room and outer space mixed into one impossible place", "Voyager 1 does not match reference",
                    "the same planet drawn twice", "Bink has an extra arm", "comic panel layout", "a rocket instead of the probe"):
        assert picture_check.is_clear(problem), problem
    for problem in ("Bink is waving instead of pointing", "Bink is missing his cap", "planets not receded far behind", "Bink mascot is missing"):
        assert not picture_check.is_clear(problem), problem


def test_fix_this_picture_remembers_what_was_wrong(tmp_path, monkeypatch):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    pid = explainer.create_import("TITLE: x\n## One\n" + "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है।\n" * 12)["id"]
    explainer.write_script_file(pid, {"title": "x", "setting": "s", "sections": [{"heading": "h", "beats": [{"text": "a", "image_prompt": "one", "bink": "none", "impact": False, "pause_before": 0.0}]}]})
    root = explainer.project_dir(pid)
    make_picture(root / "images" / "beat_001.jpg")
    explainer.regenerate_picture(pid, 1, "two Binks and text on the book")
    assert not (root / "images" / "beat_001.jpg").is_file()
    assert picture_check.last_problems(root)["beat_001.jpg"] == "two Binks and text on the book"
    prompt = explainer.build_image_prompt({"image_prompt": "one", "bink": "none"}, "s", "look", avoid="two Binks and text on the book")
    assert "two Binks and text on the book" in prompt


def test_the_automatic_picture_check_is_on_by_default():
    # 2026-12-02: broken pictures (three arms, cut heads, odd eyes) reached the videos while the check was off, so every picture is checked again
    from app.config import AppConfig as Settings
    assert Settings.model_fields["explainer_picture_check"].default is True


def _project_with_pictures(tmp_path, monkeypatch, count):
    monkeypatch.setattr(app_config.get_config(), "explainer_output_dir", tmp_path)
    monkeypatch.setattr(explainer, "start", lambda project_id: True)
    pid = explainer.create_import("TITLE: x\n## One\n" + "यह एक छोटा सा परीक्षण वाक्य है जो हिंदी में लिखा गया है।\n" * 12)["id"]
    root = explainer.project_dir(pid)
    beats = [{"text": str(i), "image_prompt": f"p{i}", "bink": "none", "impact": False, "pause_before": 0.0} for i in range(1, count + 1)]
    explainer.write_script_file(pid, {"title": "x", "setting": "s", "second_pictures": False, "sections": [{"heading": "h", "beats": beats}]})
    names = [f"beat_{i:03d}.jpg" for i in range(1, count + 1)]
    for name in names:
        make_picture(root / "images" / name)

    def make(project_id, script):
        for name in names:
            if not (root / "images" / name).is_file():
                made[name] = made.get(name, 0) + 1
                make_picture(root / "images" / name)

    made: dict = {}
    monkeypatch.setattr(explainer, "stage_images", make)
    monkeypatch.setattr(explainer, "check_real", lambda project_id, script: [])
    return pid, root, names, made


def test_a_wrong_picture_is_made_again_until_it_is_right_at_most_five_pictures_and_the_last_keeps_the_checkers_remark(tmp_path, monkeypatch):
    """Every new try costs Cloudflare's free daily limit: the picture, then at most 4 new tries (5 in all, 5 checks), however often the project is stopped and continued.
    The 5th picture, if it is still wrong, stays with the checker's red remark under it (the page shows it)."""
    pid, root, names, made = _project_with_pictures(tmp_path, monkeypatch, 3)
    checked: dict = {}

    def judge(it, *a, **k):
        for name in it.names:
            checked[name] = checked.get(name, 0) + 1
        return {name: "extra arms" for name in it.names}  # the checker never likes it

    monkeypatch.setattr(picture_check, "judge_beat", judge)
    assert app_config.get_config().explainer_check_retries == 4
    for _ in range(6):
        explainer.strict_check(pid, _require_script(pid))
    assert made == {name: 4 for name in names} and checked == {name: 5 for name in names}
    assert all((root / "images" / name).is_file() for name in names)  # the last picture is kept
    assert picture_check.results(root) == {name: "extra arms" for name in names}  # ...with the remark the page shows under it


def test_a_picture_that_is_right_the_second_time_is_not_made_again_and_has_no_remark(tmp_path, monkeypatch):
    pid, root, names, made = _project_with_pictures(tmp_path, monkeypatch, 2)
    answers = {"beat_001.jpg": ["extra arms", ""], "beat_002.jpg": [""]}
    checked: dict = {}

    def judge(it, *a, **k):
        name = it.names[0]
        checked[name] = checked.get(name, 0) + 1
        return {name: answers[name].pop(0)}

    monkeypatch.setattr(picture_check, "judge_beat", judge)
    explainer.strict_check(pid, _require_script(pid))
    assert made == {"beat_001.jpg": 1} and checked == {"beat_001.jpg": 2, "beat_002.jpg": 1}  # one new picture, no more
    assert picture_check.results(root) == {"beat_001.jpg": "", "beat_002.jpg": ""}  # no remark on either
