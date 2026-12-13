"""Re-render one explainer with one continuous parallax shot per still image."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_config
from app.services import editing_director, explainer, parallax, parallax_plan
from app.services.explainer_story import flat_beats
from app.services.video_editor import VideoEditor


def render(project_id: str, output_name: str, resolution: str) -> Path:
    config = get_config()
    root = explainer.project_dir(project_id)
    script = explainer.read_script(project_id)
    timeline = explainer.load_timeline(project_id)
    beats = flat_beats(script)
    shots = explainer.make_shots(beats, timeline, root / "images", second=bool(script.get("second_pictures")))
    if len(shots) != len(beats) and not script.get("second_pictures"):
        raise RuntimeError(f"Expected one shot per still: got {len(shots)} shots for {len(beats)} beats")

    plan = editing_director.load_or_create(root, beats, timeline)
    editing_director.apply(shots, plan)
    decisions = parallax_plan.direct(
        shots,
        beats,
        mode="all",
        share=1.0,
        strength=config.explainer_parallax_strength,
        vertical=False,
    )
    if len(decisions) != len(shots):
        raise RuntimeError(f"Expected depth motion on every still: planned {len(decisions)} of {len(shots)}")

    explainer.write_state(
        project_id,
        parallax=True,
        parallax_mode="all",
        parallax_summary=f"{len(decisions)} of {len(beats)} scenes planned for continuous depth motion (all mode)",
    )

    # Build depth maps first so progress is visible and concurrent shot rendering
    # only has to animate and encode the already-prepared layers.
    for index, shot in enumerate(shots, start=1):
        print(f"Preparing depth {index}/{len(shots)}: {shot.image.name}", flush=True)
        parallax.make_depth(shot.image)

    audio = root / "audio" / "mix.wav"
    if not audio.is_file():
        raise FileNotFoundError(audio)
    destination = root / output_name
    editor = VideoEditor(config.ffmpeg_executable, config.ffprobe_executable, Path(config.fonts_dir))
    print(f"Rendering {len(shots)} continuous parallax shots at {resolution}", flush=True)
    with tempfile.TemporaryDirectory(prefix="single-parallax-", dir=root) as temporary:
        staged, _ = editor.render(
            title="",
            shots=shots,
            audio=audio,
            resolution=resolution,
            project_root=Path(temporary),
        )
        os.replace(staged, destination)
    print(f"READY: {destination}", flush=True)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("project_id")
    parser.add_argument("--output", default="final-parallax-single.mp4")
    parser.add_argument("--resolution", default="1920x1080")
    args = parser.parse_args()
    render(args.project_id, args.output, args.resolution)


if __name__ == "__main__":
    main()
