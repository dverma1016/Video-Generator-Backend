"""Build a standalone authored-layer parallax demo without changing the app pipeline."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_config
from app.services import parallax


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE = PROJECT_ROOT / "output" / "long_videos" / "2026-12-10_003" / "images" / "beat_002.jpg"
SOURCE_DEPTH = PROJECT_ROOT / "output" / "long_videos" / "2026-12-10_003" / "parallax" / "beat_002.d2.png"
DEMO_ROOT = PROJECT_ROOT / "output" / "layered_parallax_demo"
DEMO_IMAGE = DEMO_ROOT / "images" / "child.jpg"
PLATES = DEMO_ROOT / "parallax" / "child"
OUTPUT = DEMO_ROOT / "layered-child-parallax-preview.mp4"


def authored_plates() -> None:
    source = cv2.imread(str(SOURCE), cv2.IMREAD_COLOR)
    depth8 = cv2.imread(str(SOURCE_DEPTH), cv2.IMREAD_GRAYSCALE)
    if source is None or depth8 is None:
        raise RuntimeError("The source picture or depth map is missing")
    height, width = source.shape[:2]
    depth = cv2.resize(depth8, (width, height), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
    cuts = parallax._thresholds(depth, 3)
    if len(cuts) != 2:
        raise RuntimeError(f"Expected three useful depth bands, got cuts {cuts}")
    guide = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    edges = [-1.0, *cuts, 2.0]
    ring = max(2, round(width / 400))
    pictures: list[tuple[np.ndarray, np.ndarray]] = []
    for index in range(3):
        low, high = edges[index], edges[index + 1]
        if index == 0:
            alpha = np.ones((height, width), np.float32)
        else:
            alpha = np.clip(1.0 / (1.0 + np.exp(-(depth - low) / 0.012)), 0.0, 1.0)
            alpha = np.clip(parallax._guided(guide, alpha, radius=3, eps=1e-3), 0.0, 1.0)
        nearer = depth > high
        hidden = cv2.dilate(
            nearer.astype(np.uint8), np.ones((2 * ring + 1, 2 * ring + 1), np.uint8)
        ).astype(bool) if nearer.any() else nearer
        pictures.append((parallax._paint_in(source, hidden), alpha))

    DEMO_IMAGE.parent.mkdir(parents=True, exist_ok=True)
    PLATES.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE, DEMO_IMAGE)
    cv2.imwrite(str(PLATES / "background.png"), pictures[0][0])
    for name, (picture, alpha) in zip(("midground", "foreground"), pictures[1:]):
        alpha8 = np.clip(np.rint(alpha * 255), 0, 255).astype(np.uint8)
        alpha8[alpha8 < 2] = 0
        alpha8[alpha8 > 253] = 255
        cv2.imwrite(str(PLATES / f"{name}.png"), np.dstack([picture, alpha8]))


def render() -> None:
    config = get_config()
    raw = OUTPUT.with_name("layered-child-parallax-preview.raw.mp4")
    parallax.render(
        DEMO_IMAGE,
        1920,
        1080,
        8 * 30,
        raw,
        ffmpeg=config.ffmpeg_executable,
        look="eq=contrast=1.045:saturation=1.06:brightness=-0.004,unsharp=5:5:0.28:5:5:0",
        fps=30,
        intensity=0.68,
        style="arc",
        direction=1,
        ambient="dust",
        strength=1.2,
    )
    subprocess.run(
        [
            config.ffmpeg_executable, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(raw), "-f", "lavfi", "-t", "8", "-i", "anullsrc=r=48000:cl=stereo",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart", str(OUTPUT),
        ],
        check=True,
    )
    raw.unlink(missing_ok=True)


if __name__ == "__main__":
    authored_plates()
    render()
    print(OUTPUT)
