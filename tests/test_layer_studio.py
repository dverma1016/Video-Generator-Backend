import json
import numpy as np

from app.services import layer_studio as ls


def test_fit_canvas_makes_16_9_and_9_16():
    square = np.random.default_rng(1).integers(0, 255, (1024, 1024, 3), dtype=np.uint8)
    assert ls.fit_canvas(square, 1920, 1080).shape == (1080, 1920, 3)
    assert ls.fit_canvas(square, 1080, 1920).shape == (1920, 1080, 3)


def test_foreground_layers_are_transparent_and_cover_only_edges():
    bg = np.full((540, 960, 3), (40, 120, 200), np.uint8)
    for layer in (ls.grass_layer(960, 540, bg), ls.branch_layer(960, 540, bg)):
        assert layer.shape == (540, 960, 4)
        assert layer[..., 3].min() == 0 and layer[..., 3].max() > 0
        assert (layer[..., 3] > 24).mean() < 0.35  # a framing layer, not a wall


def test_composite_uses_straight_colours():
    bg = np.full((4, 4, 3), 100, np.uint8)
    layer = np.zeros((4, 4, 4), np.uint8)
    layer[..., :3] = 200
    layer[..., 3] = 128
    out = ls._composite(bg, [layer])
    assert 148 <= int(out[0, 0, 0]) <= 152


# ---------------------------------------------------------------- pipeline hook (offline: fake picture clients, no network)
import cv2
import pytest

from app.services import explainer


class FakeSchnell:
    def __init__(self):
        self.prompts = []

    def square(self, prompt, seed=None):
        self.prompts.append(prompt)
        rng = np.random.default_rng(len(self.prompts))
        return rng.integers(60, 200, (1024, 1024, 3), dtype=np.uint8)


def _plan(figures=1, near=("grass",)):
    sides = ["left", "right", "center"]
    return ls.Plan(background="a valley at dawn", figures=[ls.Figure(what=f"figure {i}", side=sides[i], size=0.5, depth=0.3 + 0.2 * i) for i in range(figures)], near=list(near))


def _fake_cut(picture):
    out = cv2.cvtColor(picture, cv2.COLOR_BGR2BGRA)
    out[..., 3] = 0
    cv2.ellipse(out, (550, 600), (150, 300), 0, 0, 360, (0, 0, 0, 255), -1)  # a round figure, not a box (a box is rejected as painted background)
    out[..., :3] = np.where(out[..., 3:4] > 0, picture, 0)
    return out


def test_make_scene_writes_as_many_layers_as_the_plan_has_and_clears_old_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(ls, "cut_out", _fake_cut)
    folder = tmp_path / "parallax" / "beat_005"
    folder.mkdir(parents=True)
    (folder / "midground.png").write_bytes(b"old")
    made = ls.make_scene(tmp_path, 5, _plan(3, ("grass", "branch")), "anime", FakeSchnell(), 960, 540)
    assert made == {"layers": 6, "figures": 3, "near": 2}
    rows = json.loads((folder / "layers.json").read_text(encoding="utf-8"))
    assert [row["file"] for row in rows][0] == "background.png" and len(rows) == 6
    assert [row["depth"] for row in rows] == sorted(row["depth"] for row in rows)  # far to near
    assert not (folder / "midground.png").exists()
    assert cv2.imread(str(tmp_path / "images" / "beat_005.jpg")).shape == (540, 960, 3)
    for row in rows[1:]:
        plate = cv2.imread(str(folder / row["file"]), cv2.IMREAD_UNCHANGED)
        assert plate.shape == (540, 960, 4) and plate[..., 3].min() == 0 and plate[..., 3].max() > 0
    made = ls.make_scene(tmp_path, 5, ls.Plan(background="x"), "anime", FakeSchnell(), 960, 540)
    assert made["layers"] == 1 and not list(folder.glob("figure_*.png")) and not list(folder.glob("near_*.png"))  # a plain place keeps no stale plates


def test_a_cut_out_that_kept_a_box_of_background_is_detected():
    box = np.zeros((300, 300, 4), np.uint8)
    box[40:140, 20:280, 3] = 255
    cv2.ellipse(box, (150, 220), (50, 70), 0, 0, 360, (0, 0, 0, 255), -1)
    round_figure = np.zeros((300, 300, 4), np.uint8)
    cv2.ellipse(round_figure, (150, 150), (70, 140), 0, 0, 360, (0, 0, 0, 255), -1)
    assert ls.has_box_edge(box) and not ls.has_box_edge(round_figure)


def test_plate_manifest_reads_any_number_of_layers_and_the_old_three_names(tmp_path):
    from app.services import parallax_plan

    image = tmp_path / "images" / "beat_001.jpg"
    folder = tmp_path / "parallax" / "beat_001"
    folder.mkdir(parents=True)
    image.parent.mkdir()
    image.write_bytes(b"x")
    for name in ("background", "midground", "foreground"):  # the old convention
        (folder / f"{name}.png").write_bytes(b"x")
    assert [row["file"] for row in parallax_plan.plate_manifest(image)] == ["background.png", "midground.png", "foreground.png"]
    for name in ("figure_1", "figure_2", "near_1"):
        (folder / f"{name}.png").write_bytes(b"x")
    (folder / "layers.json").write_text(json.dumps([
        {"file": "background.png", "name": "Background", "depth": 0.05}, {"file": "near_1.png", "name": "Grass", "depth": 0.92},
        {"file": "figure_2.png", "name": "B", "depth": 0.6}, {"file": "figure_1.png", "name": "A", "depth": 0.3}, {"file": "../evil.png", "name": "x", "depth": 0.5}]), encoding="utf-8")
    assert [row["file"] for row in parallax_plan.plate_manifest(image)] == ["background.png", "figure_1.png", "figure_2.png", "near_1.png"]
    (folder / "background.png").unlink()
    assert parallax_plan.plate_manifest(image) == []  # no background: no authored scene


def test_layer_view_and_drop_plates(tmp_path, monkeypatch):
    monkeypatch.setattr(explainer, "project_dir", lambda project_id: tmp_path)
    (tmp_path / "images").mkdir()
    assert explainer.layer_view("p", 3) == []
    folder = tmp_path / "parallax" / "beat_003"
    folder.mkdir(parents=True)
    (folder / "background.png").write_bytes(b"x")
    assert explainer.layer_view("p", 3) == []  # a background alone is not a layered scene
    (folder / "figure_1.png").write_bytes(b"x")
    (folder / "layers.json").write_text(json.dumps([{"file": "background.png", "name": "Background", "depth": 0.05}, {"file": "figure_1.png", "name": "Farmer", "depth": 0.5}]), encoding="utf-8")
    view = explainer.layer_view("p", 3)
    assert [row["id"] for row in view] == ["background", "figure_1"] and view[1]["name"] == "Farmer"
    explainer.drop_plates(tmp_path, "beat_003.jpg")
    assert explainer.layer_view("p", 3) == []


def test_layered_scenes_is_for_the_bink_channel_only(monkeypatch):
    monkeypatch.setattr(explainer.get_config(), "explainer_layered_scenes", True)
    monkeypatch.setattr(explainer, "state_or_empty", lambda project_id: {"channel": "bink"})
    assert explainer.layered_scenes("p") is True
    monkeypatch.setattr(explainer, "state_or_empty", lambda project_id: {"channel": "binkai"})
    assert explainer.layered_scenes("p") is False
    monkeypatch.setattr(explainer, "state_or_empty", lambda project_id: {"channel": "binkai", "layered_scenes": True})
    assert explainer.layered_scenes("p") is True


def test_host_scene_puts_bink_first_and_a_flagged_figure_falls_back_to_the_place(tmp_path, monkeypatch):
    seen = {}

    def fake_decompose(providers, beat, look):
        return ls.Plan(background="a hill", figures=[ls.Figure(what="a farmer", side="left", size=0.6, depth=0.5), ls.Figure(what="an ox", side="right", size=0.3, depth=0.3)], near=["grass"])

    def fake_make(root, number, plan, look, client, width, height, seed=7, subject_client=None):
        seen.setdefault("figures", []).append([figure.what for figure in plan.figures])
        if plan.figures:
            raise explainer.ImageFlagged("blocked")
        return {"layers": 1}

    monkeypatch.setattr(ls, "decompose", fake_decompose)
    monkeypatch.setattr(ls, "make_scene", fake_make)
    explainer.make_layered_picture("p", tmp_path, 4, {"number": 4, "image_prompt": "x"}, "Style. Every picture of this video is drawn in one style.", False, FakeSchnell(), object(), True, False)
    name = explainer.get_config().explainer_character_name
    assert seen["figures"][0][0].startswith(name) and seen["figures"][0][1:] == ["a farmer", "an ox"]  # Bink first, the others stay
    assert seen["figures"][1] == []  # then the place alone


def test_layer_look_drops_the_wide_picture_tail():
    assert explainer.layer_look("Bold anime. Every picture of this video is drawn in one style. Wide 16:9.") == "Bold anime."


def test_schnell_pictures_are_counted_in_the_quota_page():
    from app.services import keypool

    url = "https://api.cloudflare.com/client/v4/accounts/a/ai/run/@cf/black-forest-labs/flux-1-schnell"
    assert 90 <= keypool._estimated_cloudflare_neurons(url, None, {"prompt": "x", "steps": 8}) <= 100
