import json

from app.services import picture_check


class FakeResponse:
    status_code = 200

    def __init__(self, tiles):
        self.tiles = tiles

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": "```json\n" + json.dumps({"tiles": self.tiles}) + "\n```"}]}}]}


def test_judge_reads_the_answer_and_only_clearly_broken_tiles_have_a_problem(tmp_path, monkeypatch):
    sheet = tmp_path / "s.jpg"
    sheet.write_bytes(b"x")
    monkeypatch.setattr(picture_check.httpx, "post", lambda *a, **k: FakeResponse([{"tile": 1, "ok": True, "problem": ""}, {"tile": 2, "ok": False, "problem": "six fingers"}, {"tile": 3, "ok": False}]))
    assert picture_check.judge("k", "m", sheet, 3) == {1: "", 2: "six fingers", 3: "looks broken"}


def test_a_broken_picture_is_made_again_once_then_flagged(tmp_path, monkeypatch):
    (tmp_path / "images").mkdir()
    for name in ("beat_001.jpg", "beat_002.jpg"):
        (tmp_path / "images" / name).write_bytes(b"x")
    verdicts = iter([{"beat_001.jpg": "", "beat_002.jpg": "melted hand"}, {"beat_002.jpg": "melted hand"}])
    monkeypatch.setattr(picture_check, "check", lambda root, names, *a: {n: v for n, v in next(verdicts).items() if n in names})
    redo, flagged = picture_check.review(tmp_path, ["beat_001.jpg", "beat_002.jpg"], "ffmpeg", tmp_path, "k", "m")
    assert redo == ["beat_002.jpg"] and flagged == [] and picture_check.results(tmp_path) == {"beat_001.jpg": ""}
    redo, flagged = picture_check.review(tmp_path, ["beat_001.jpg", "beat_002.jpg"], "ffmpeg", tmp_path, "k", "m")  # the new picture is still bad
    assert redo == [] and flagged == ["beat_002.jpg"] and picture_check.results(tmp_path)["beat_002.jpg"] == "melted hand"


def test_a_picture_made_again_or_uploaded_by_the_user_is_handled(tmp_path):
    (tmp_path / "images").mkdir()
    picture_check._write(tmp_path, {"results": {"beat_003.jpg": "bad"}, "retries": {"beat_003.jpg": 1}})
    picture_check.forget(tmp_path, "beat_003.jpg")
    assert picture_check.results(tmp_path) == {} and picture_check._read(tmp_path)["retries"] == {}
    picture_check.forget(tmp_path, "beat_004.jpg", accept=True)
    assert picture_check.results(tmp_path) == {"beat_004.jpg": ""}


def test_the_contact_sheet_is_made_with_numbers(tmp_path):
    import shutil
    from app.config import get_config
    config = get_config()
    ffmpeg = shutil.which(config.ffmpeg_executable) or config.ffmpeg_executable
    make = __import__("subprocess")
    folder = tmp_path / "images"
    folder.mkdir()
    for i in range(1, 4):
        make.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=1344x768", "-frames:v", "1", str(folder / f"beat_00{i}.jpg")], check=True)
    sheet = tmp_path / "sheet.jpg"
    picture_check.contact_sheet(ffmpeg, config.fonts_dir, folder, [f"beat_00{i}.jpg" for i in range(1, 4)], sheet)
    assert sheet.is_file() and sheet.stat().st_size > 2000
