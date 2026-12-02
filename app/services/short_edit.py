"""Re-open a finished Short and expand its visual plan without rewriting speech."""
import json
from pathlib import Path


def invalidate_render_cache(root: Path) -> None:
    """Remove only derived video renders; story, voice and source pictures stay."""
    renders = root / "renders"
    if renders.is_dir():
        for pattern in ("shot_*.mp4", "shot_*.part.mp4"):
            for path in renders.glob(pattern):
                path.unlink(missing_ok=True)
        for name in ("joined.mp4", "concat.txt"):
            (renders / name).unlink(missing_ok=True)
    (root / "final.mp4").unlink(missing_ok=True)


def expand_picture_plan(root: Path, scenes: list) -> tuple[int, int]:
    """Give every beat its own wide + close visual and return (before, after)."""
    story_path = root / "story.json"
    if not story_path.is_file():
        raise FileNotFoundError("The story has not been written yet")
    story = json.loads(story_path.read_text(encoding="utf-8"))
    beats = story.get("beats", [])
    before = sum(1 for beat in beats if beat.get("new_image", True)) * 2
    for beat in beats:
        beat["new_image"] = True
    story_path.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
    for scene in scenes:
        scene.image_path = f"images/scene_{scene.scene_number:03d}.png"
        scene.generation_status = "pending"
    invalidate_render_cache(root)
    return before, len(beats) * 2
