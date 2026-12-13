from pathlib import Path

import pytest

from app.services.video_editor import MOTIONS, Shot, VideoEditor, _look_filters, _motion_expressions


def test_editor_balances_intentional_holds_with_cinematic_pushes():
    assert "hold" in MOTIONS
    assert "push_in" in MOTIONS and "pull_out" in MOTIONS


def test_pan_uses_easing_and_small_constant_scale_reframe():
    x, y = _motion_expressions("pan_right", frames=91, width=1080, height=1920)
    assert "cos" in x and "n/90" in x
    assert "zoom" not in x + y
    assert "(in_h-out_h)/2" == y


def test_hold_is_perfectly_still_and_impact_only_shakes_position():
    hold = _motion_expressions("hold", frames=60, width=1080, height=1920)
    impact = _motion_expressions("impact", frames=60, width=1080, height=1920)
    assert hold == ("(in_w-out_w)/2", "(in_h-out_h)/2")
    assert "sin" in impact[0] and "cos" in impact[1]
    assert "zoom" not in "".join(impact)


def test_cinematic_look_combines_grade_atmosphere_and_transition():
    shot = Shot(1, Path("image.png"), 0, 2, grade="vivid", atmosphere="dramatic", transition="flash")
    filters = _look_filters(shot, 60)
    assert "saturation=1.16" in filters
    assert "noise=" in filters and "vignette=" in filters
    assert "fade=t=in" in filters and "color=white" in filters


@pytest.mark.parametrize(("resolution", "title", "callout"), [
    ("1080x1920", "", ""),
    ("720x1280", "Hook title", ""),
    ("1920x1080", "", "Key fact"),
])
def test_final_render_ignores_cached_and_timed_subtitles(monkeypatch, tmp_path, resolution, title, callout):
    from app.services import video_editor

    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    cached = tmp_path / "subtitles" / "captions.ass"
    cached.parent.mkdir()
    cached.write_text("Old caption cache", encoding="utf-8")
    commands = []

    def run(command, label, **_):
        commands.append(command)
        Path(command[-1]).touch()

    monkeypatch.setattr(video_editor, "_run", run)
    monkeypatch.setattr(editor, "require_tools", lambda: None)
    monkeypatch.setattr(editor, "_render_or_reuse_shot", lambda *args: None)
    monkeypatch.setattr(editor, "validate", lambda _path, expected: expected)

    shot = Shot(1, tmp_path / "image.png", 0, 1, callout=callout,
                words=[{"text": "Spoken marker", "start": 0.2, "end": 0.8}])
    editor.render(title=title, shots=[shot], audio=tmp_path / "voice.wav", resolution=resolution, project_root=tmp_path)

    command = commands[-1]
    filters = command[command.index("-vf") + 1]
    assert "captions.ass" not in filters
    assert [command[i + 1] for i, arg in enumerate(command) if arg == "-map"] == ["0:v:0", "1:a:0"]
    if title or callout:
        assert "graphics.ass" in filters
        graphics = (tmp_path / "renders" / "graphics.ass").read_text(encoding="utf-8-sig")
        assert (title or callout) in graphics and "Spoken marker" not in graphics
    else:
        assert "ass=" not in filters


def test_a_verified_shot_is_reused_without_rendering(monkeypatch, tmp_path):
    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    clip = tmp_path / "shot_001.mp4"
    clip.write_bytes(b"already complete")
    monkeypatch.setattr(editor, "_valid_shot", lambda path, frames, width, height: path == clip)
    monkeypatch.setattr(editor, "_render_shot", lambda *args: (_ for _ in ()).throw(AssertionError("must reuse")))

    editor._render_or_reuse_shot(Shot(1, Path("image.png"), 0, 1), 0, 1080, 1920, clip, 30)


def test_parallax_fallback_is_used_for_the_video_but_does_not_poison_depth_cache(monkeypatch, tmp_path):
    from app.services import parallax, video_editor

    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    shot = Shot(1, tmp_path / "image.png", 0, 1, parallax=True, parallax_style="truck", render_key="depth")
    depth_clip = tmp_path / "renders" / f"shot_001_depth_{video_editor.RENDER_VERSION}.mp4"
    fallback_clip = depth_clip.with_suffix(".flat.mp4")
    concat = depth_clip.parent / "concat.txt"
    attempts = []

    def render_depth(_image, _width, _height, _frames, target, **_):
        attempts.append(target)
        if len(attempts) == 1:
            raise RuntimeError("depth model unavailable")
        target.write_bytes(b"layered shot")

    monkeypatch.setattr(parallax, "render", render_depth)
    monkeypatch.setattr(video_editor, "_run", lambda command, *_args, **_kwargs: Path(command[-1]).write_bytes(b"flat encode"))
    monkeypatch.setattr(editor, "require_tools", lambda: None)
    monkeypatch.setattr(editor, "_valid_shot", lambda path, *_: path.is_file())
    monkeypatch.setattr(editor, "validate", lambda _path, expected: expected)
    render_args = dict(title="", shots=[shot], audio=tmp_path / "audio.wav", resolution="1920x1080", project_root=tmp_path)

    editor.render(**render_args)
    assert not shot.parallax_rendered and shot.parallax_error == "depth model unavailable"
    assert fallback_clip.is_file() and not depth_clip.exists()
    assert fallback_clip.name in concat.read_text(encoding="utf-8")

    editor.render(**render_args)
    assert shot.parallax_rendered and not shot.parallax_error
    assert depth_clip.read_bytes() == b"layered shot"
    assert depth_clip.name in concat.read_text(encoding="utf-8")

    editor.render(**render_args)
    assert len(attempts) == 2 and shot.parallax_rendered and not shot.parallax_error


def test_a_complete_shot_is_kept_when_ffmpeg_is_interrupted_during_exit(monkeypatch, tmp_path):
    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    clip = tmp_path / "shot_018.mp4"

    def render(_shot, _index, _width, _height, destination, _frames):
        destination.write_bytes(b"complete mp4")
        raise RuntimeError("Exiting normally, received signal 2")

    monkeypatch.setattr(editor, "_render_shot", render)
    monkeypatch.setattr(editor, "_valid_shot", lambda path, frames, width, height: path.name.endswith(".part.mp4") and path.is_file())
    editor._render_or_reuse_shot(Shot(18, Path("image.png"), 0, 1), 17, 1080, 1920, clip, 106)

    assert clip.read_bytes() == b"complete mp4"
    assert not (tmp_path / "shot_018.part.mp4").exists()


def test_an_incomplete_interrupted_shot_still_fails_and_is_removed(monkeypatch, tmp_path):
    editor = VideoEditor("ffmpeg", "ffprobe", tmp_path)
    clip = tmp_path / "shot_018.mp4"

    def render(_shot, _index, _width, _height, destination, _frames):
        destination.write_bytes(b"partial")
        raise RuntimeError("interrupted")

    monkeypatch.setattr(editor, "_render_shot", render)
    monkeypatch.setattr(editor, "_valid_shot", lambda *args: False)
    with pytest.raises(RuntimeError, match="interrupted"):
        editor._render_or_reuse_shot(Shot(18, Path("image.png"), 0, 1), 17, 1080, 1920, clip, 106)
    assert not (tmp_path / "shot_018.part.mp4").exists()


def _rendered_graph(monkeypatch, tmp_path, shot, width=1920, height=1080):
    import app.services.video_editor as editor_module

    seen: list[list[str]] = []
    monkeypatch.setattr(editor_module, "_run", lambda command, label, timeout=900: seen.append(command))
    VideoEditor("ffmpeg", "ffprobe", tmp_path)._render_shot(shot, 0, width, height, tmp_path / "out.mp4", 90)
    return seen[0][seen[0].index("-vf") + 1]


def _picture(tmp_path, width, height):
    from PIL import Image

    path = tmp_path / f"picture_{width}x{height}.png"
    Image.new("RGB", (width, height)).save(path)
    return path


def _upscale(graph, picture_width, picture_height):
    """How many output pixels one picture pixel becomes, read from the first (largest) scale of the graph."""
    first = graph.split(",")[0].removeprefix("scale=").split(":")
    canvas_width, canvas_height = int(first[0]), int(first[1])
    cover = max(canvas_width / picture_width, canvas_height / picture_height)  # force_original_aspect_ratio=increase
    return cover / 2  # the canvas is drawn at RENDER_SCALE (2x) and scaled down to the video size


def test_a_close_look_never_blows_a_picture_up_past_the_quality_limit(monkeypatch, tmp_path):
    from app.services.video_editor import MAX_UPSCALE

    picture = _picture(tmp_path, 1344, 768)  # the long-video picture size, already 1.43x in a 1920x1080 video
    for motion in ("hold", "pan_right", "drift_up", "push_in", "pull_out", "impact"):
        shot = Shot(1, picture, 0, 3, zoom=1.6, motion=motion)
        graph = _rendered_graph(monkeypatch, tmp_path, shot)
        peak = _upscale(graph, 1344, 768)
        if motion in ("push_in", "pull_out"):
            peak *= 1 + float(graph.split("1+")[1].split("*")[0])
        assert peak <= MAX_UPSCALE + 0.01, (motion, peak)


def test_a_large_picture_keeps_its_requested_close_look(monkeypatch, tmp_path):
    picture = _picture(tmp_path, 3840, 2160)
    graph = _rendered_graph(monkeypatch, tmp_path, Shot(1, picture, 0, 3, zoom=1.45, motion="hold"))
    assert graph.startswith(f"scale={round(3840 * 1.45 / 2) * 2}:{round(2160 * 1.45 / 2) * 2}:")


def test_a_still_shot_needs_no_extra_room_around_the_frame(monkeypatch, tmp_path):
    picture = _picture(tmp_path, 1344, 768)
    graph = _rendered_graph(monkeypatch, tmp_path, Shot(1, picture, 0, 3, motion="hold"))
    assert graph.startswith("scale=3840:2160:")


def test_expanding_pictures_invalidates_only_derived_video_files(tmp_path):
    from types import SimpleNamespace

    from app.services.short_edit import expand_picture_plan

    (tmp_path / "images").mkdir()
    (tmp_path / "audio").mkdir()
    (tmp_path / "renders").mkdir()
    (tmp_path / "images" / "scene_001.png").write_bytes(b"picture")
    (tmp_path / "audio" / "voice.wav").write_bytes(b"voice")
    (tmp_path / "renders" / "shot_001.mp4").write_bytes(b"render")
    (tmp_path / "final.mp4").write_bytes(b"final")
    (tmp_path / "story.json").write_text(
        '{"beats":[{"beat_number":1,"new_image":true},{"beat_number":2,"new_image":false}]}', encoding="utf-8"
    )
    scenes = [SimpleNamespace(scene_number=1, image_path="images/scene_001.png", generation_status="done"),
              SimpleNamespace(scene_number=2, image_path="images/scene_001.png", generation_status="done")]

    assert expand_picture_plan(tmp_path, scenes) == (2, 4)
    assert scenes[1].image_path == "images/scene_002.png"
    assert (tmp_path / "images" / "scene_001.png").is_file()
    assert (tmp_path / "audio" / "voice.wav").is_file()
    assert not (tmp_path / "renders" / "shot_001.mp4").exists()
    assert not (tmp_path / "final.mp4").exists()

