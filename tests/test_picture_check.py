import json

from PIL import Image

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
    folder = tmp_path / "images"
    folder.mkdir()
    for i in range(1, 4):
        with Image.new("RGB", (1344, 768), "blue") as picture:
            picture.save(folder / f"beat_00{i}.jpg")
    sheet = tmp_path / "sheet.jpg"
    picture_check.contact_sheet("unavailable-ffmpeg", tmp_path, folder, [f"beat_00{i}.jpg" for i in range(1, 4)], sheet)
    with Image.open(sheet) as picture:
        assert picture.size == (1920, 360)
        for offset in (0, 640, 1280):
            badge = picture.crop((offset + 10, 10, offset + 50, 70))
            assert badge.getextrema()[0][1] > 220  # white number on each blue tile


def test_a_picture_made_of_panels_is_found_without_asking_an_ai(tmp_path):
    from PIL import Image, ImageDraw
    from app.services import picture_check
    plain, panels = tmp_path / "plain.jpg", tmp_path / "panels.jpg"
    Image.new("RGB", (1344, 768), (40, 60, 120)).save(plain)
    image = Image.new("RGB", (1344, 768), (40, 60, 120))
    draw = ImageDraw.Draw(image)
    draw.rectangle((700, 0, 1344, 768), fill=(200, 120, 60))
    draw.rectangle((696, 0, 706, 768), fill=(255, 255, 255))
    image.save(panels)
    assert picture_check.is_collage(panels) and not picture_check.is_collage(plain)
