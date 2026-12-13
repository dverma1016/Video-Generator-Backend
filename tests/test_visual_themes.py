import numpy as np
from PIL import Image

from app.services import picture_check, visual_themes


def test_fourteen_looks_each_with_a_style_and_a_check_line():
    assert len(visual_themes.THEMES) == 14 and len({t["id"] for t in visual_themes.THEMES}) == 14
    for theme in visual_themes.THEMES:
        assert theme["style"] and theme["check"] and theme["summary"]
    assert "9:16" in visual_themes.style_text("flat_vector", True) and "16:9" in visual_themes.style_text("flat_vector")
    assert visual_themes.style_text("") == "" and visual_themes.check_text("nope") == ""
    assert "wrong style" in visual_themes.check_text("pixar_3d")


def test_black_bars_are_found(tmp_path):
    picture = np.full((360, 640, 3), 140, np.uint8)
    plain = tmp_path / "plain.jpg"
    Image.fromarray(picture).save(plain)
    picture[:40] = 0
    picture[-40:] = 0
    barred = tmp_path / "barred.jpg"
    Image.fromarray(picture).save(barred)
    assert picture_check.has_black_bars(barred) and not picture_check.has_black_bars(plain)


def test_a_collage_found_by_the_asker_is_marked_wrong(tmp_path, monkeypatch):
    image = tmp_path / "images"
    image.mkdir()
    Image.fromarray(np.full((360, 640, 3), 120, np.uint8)).save(image / "beat_001.jpg")
    monkeypatch.setattr(picture_check, "COLLAGE_ASKER", lambda path: True)
    item = picture_check.BeatItem(names=["beat_001.jpg"], expected="x", references=[], extra="")
    result = picture_check.judge_beat(item, tmp_path, "ffmpeg", tmp_path, "", "", "", "")
    assert result["beat_001.jpg"].startswith("collage")


def test_each_channel_has_its_own_default_look():
    from app.services import explainer

    assert explainer.project_theme({}) == "anime_cel"
    assert explainer.project_theme({"channel": "binkai"}) == "clay"
    assert explainer.project_theme({"channel": "binkai", "theme": "flat_vector"}) == "flat_vector"
