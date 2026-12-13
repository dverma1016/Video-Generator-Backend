from pathlib import Path

from app.services import parallax_plan as pp
from app.services.video_editor import Shot


def beats(*prompts, extra=None):
    extra = extra or {}
    return [{"number": i + 1, "text": f"line {i}", "image_prompt": p, "impact": False, **extra.get(i, {})} for i, p in enumerate(prompts)]


def fake(score):
    return lambda path: {"score": score[path.name], "near": 0.2, "cx": 0.3, "cy": 0.5, "ground": 0.3}


def test_close_up_is_not_a_candidate_and_wide_is():
    assert not pp.is_candidate({"image_prompt": "extreme close-up of a hand", "text": ""})
    assert pp.is_candidate({"image_prompt": "wide view of a village street", "text": ""})
    assert not pp.is_candidate({"image_prompt": "wide street", "text": "", "parallax": "off"})
    assert pp.is_candidate({"image_prompt": "a face", "text": "", "parallax": "dolly_in"})


def test_auto_picks_only_good_pictures_with_varied_moves():
    b = beats(*["wide village street"] * 6)
    images = {i + 1: Path(f"p{i}.png") for i in range(6)}
    scores = {f"p{i}.png": s for i, s in enumerate([0.9, 0.2, 0.8, 0.3, 0.7, 0.95])}
    plan = pp.plan(b, images, mode="auto", share=0.5, analyzer=fake(scores))
    assert set(plan) == {1, 3, 6}
    assert 2 not in plan and 4 not in plan
    styles = [plan[n]["style"] for n in sorted(plan)]
    assert all(a != c for a, c in zip(styles, styles[1:]))


def test_forced_and_off_and_all():
    b = beats("wide street", "wide street", "wide street", extra={0: {"parallax": "rise"}, 1: {"parallax": "off"}})
    images = {n: Path(f"p{n}.png") for n in (1, 2, 3)}
    plan = pp.plan(b, images, mode="auto", analyzer=fake({"p1.png": 0.1, "p2.png": 0.9, "p3.png": 0.1}))
    assert plan[1]["style"] == "rise" and 2 not in plan and 3 not in plan
    plan = pp.plan(b, images, mode="all", analyzer=fake({"p1.png": 0.1, "p2.png": 0.9, "p3.png": 0.1}))
    assert set(plan) == {1, 3}


def test_apply_changes_render_key():
    shot = Shot(number=1, image=Path("a.png"), start=0, duration=2, beat=1)
    assert pp.apply([shot], {1: {"style": "truck", "dir": 1, "ambient": "dust"}}) == 1
    assert shot.parallax and shot.parallax_style == "truck" and "px5truckpdust" in shot.render_key


def test_scene_geometry_can_select_parallax_without_wide_keyword():
    geometry = ("a dry field seen from a doorway", "roofs across the same valley",
                "storm clouds rolling over an early field")
    assert all(pp.is_candidate(beat) for beat in beats(*geometry))
    assert not pp.is_candidate({"image_prompt": "an ancient town market with traders and many stalls"})
    assert not pp.is_candidate({"image_prompt": "A close-up of a hand with a valley in the background"})
    assert not pp.is_candidate({"image_prompt": "Two village vignettes side by side, with mountains"})
    assert not pp.is_candidate({"image_prompt": "a hand holding some grain"})
    assert not pp.is_candidate({"image_prompt": "a worried face against a blurred background"})


def test_establishing_reveal_is_layered_even_on_an_impact_beat():
    b = beats("field with a distant river behind the foreground trees", extra={0: {"impact": True}})
    assert pp.plan(b, {1: Path("p.png")}, analyzer=fake({"p.png": 0.84}))[1]["style"] == "arc"


def test_clean_wide_landscape_does_not_need_a_large_foreground_object():
    b = beats("village rooftops across a valley", "wide view of bare ground")
    files = {n: Path(f"p{n}.png") for n in (1, 2)}
    metrics = dict(score=0.52, near=0.068, layers=5, ground=0.53, edges=0.062)

    def analyzer(path):
        return metrics if path.name == "p1.png" else {**metrics, "layers": 2, "edges": 0.02}

    assert set(pp.plan(b, files, share=1, analyzer=analyzer)) == {1}


def test_auto_rejects_busy_depth_maps_even_when_the_score_is_high():
    b = beats("wide crop rows", "a child against a simple distant field", "a busy market with many traders")
    files = {n: Path(f"p{n}.png") for n in (1, 2, 3)}

    def analyzer(path):
        return {
            "score": 1.0,
            "edges": {"p1.png": 0.26, "p2.png": 0.14, "p3.png": 0.15}[path.name],
            "near": {"p1.png": 0.22, "p2.png": 0.18, "p3.png": 0.43}[path.name],
        }

    assert set(pp.plan(b, files, share=1, analyzer=analyzer)) == {2}


def test_auto_skips_generic_flat_and_short_shots_before_inference():
    b = beats("a farmer talks", "wide view of a stick-figure village", "a wide valley", "wide mountain vista", "wide village street")
    images = {n: Path(f"p{n}.png") for n in range(1, 6)}
    seen = []

    def analyzer(path):
        seen.append(path.name)
        return {"score": 0.95}

    result = pp.plan(b, images, share=1, durations={1: 5, 2: 5, 3: 1, 4: 4, 5: 4}, analyzer=analyzer)
    assert seen == ["p4.png", "p5.png"]
    assert set(result) == {4}


def test_all_mode_skips_inference_and_preserves_repeated_overrides():
    b = beats("wide view", "a face", "diagram", "wide view", extra={0: {"parallax": "rise"}, 1: {"parallax": "rise"}, 2: {"media": "diagram"}, 3: {"parallax": "off"}})

    def analyzer(path):
        raise AssertionError("all mode should not analyze before rendering")

    result = pp.plan(b, {n: Path(f"p{n}.png") for n in range(1, 5)}, mode="all", analyzer=analyzer)
    assert {n: decision["style"] for n, decision in result.items()} == {1: "rise", 2: "rise"}


def test_product_mode_normalizes_legacy_all_to_selective_auto(monkeypatch):
    from app.services import explainer

    monkeypatch.setattr(explainer, "state_or_empty", lambda project_id: {"parallax_mode": "all"})
    assert explainer.parallax_mode("legacy-project") == "auto"


def test_parallax_api_retires_all_mode_and_saves_selective_auto(monkeypatch):
    from app import explainer_api

    saved = {}
    monkeypatch.setattr(explainer_api, "_state", lambda project_id: {"id": project_id})
    monkeypatch.setattr(explainer_api.explainer, "write_state", lambda project_id, **changes: saved.update(changes) or changes)
    result = explainer_api.set_parallax("legacy-project", explainer_api.ParallaxRequest(enabled=True, mode="all"))
    assert result == saved == {
        "parallax": True,
        "parallax_mode": "auto",
        "parallax_summary": "Smart Auto selected; render again to apply depth only to suitable scenes",
    }


def test_depth_is_only_applied_to_first_picture_cut():
    primary = Shot(number=1, image=Path("a.png"), start=0, duration=4, beat=1)
    close = Shot(number=2, image=Path("b.png"), start=4, duration=4, beat=1)
    punch = Shot(number=3, image=Path("a.png"), start=8, duration=4, beat=1, punch_in=True)
    assert pp.apply([primary, close, punch], {1: {"style": "arc", "dir": 1, "ambient": ""}}) == 1
    assert primary.parallax and not close.parallax and not punch.parallax


def test_authored_background_and_cutout_skip_inference(tmp_path):
    import cv2
    import numpy as np

    from app.services import parallax

    image = tmp_path / "images" / "scene.png"
    image.parent.mkdir()
    folder = tmp_path / "parallax" / "scene"
    folder.mkdir(parents=True)
    background = np.full((32, 32, 3), 60, np.uint8)
    foreground = np.zeros((32, 32, 4), np.uint8)
    foreground[8:24, 8:24] = (200, 100, 50, 128)
    assert cv2.imwrite(str(image), background)
    assert cv2.imwrite(str(folder / "background.png"), background)
    assert cv2.imwrite(str(folder / "foreground.png"), foreground)
    result = pp.plan(beats("a close-up"), {1: image}, share=0)
    assert 1 in result
    layers = parallax.authored_layers(image)
    assert layers.depths == [0.05, 0.92]
    assert layers.pictures[-1][10, 10].tolist() == [100, 50, 25, 128]


def test_script_depth_notes_are_not_spoken():
    from app.services.script_import import _spoken

    beat, = _spoken("The valley opened up. || parallax: arc || layers: FG tall grass; MG people; BG hills", 1)
    assert beat["text"] == "The valley opened up."
    assert beat["parallax"] == "arc"
    assert beat["layers"] == "FG tall grass; MG people; BG hills"
