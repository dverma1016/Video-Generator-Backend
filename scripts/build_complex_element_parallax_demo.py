"""Create a standalone 20-element market-scene parallax proof of concept."""
from __future__ import annotations

import json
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
SOURCE = PROJECT_ROOT / "output" / "long_videos" / "2026-12-10_003" / "images" / "beat_023.jpg"
SOURCE_DEPTH = PROJECT_ROOT / "output" / "long_videos" / "2026-12-10_003" / "parallax" / "beat_023.d2.png"
DEMO_ROOT = PROJECT_ROOT / "output" / "complex_20_element_parallax_demo"
DEMO_IMAGE = DEMO_ROOT / "images" / "market.jpg"
ELEMENT_DIR = DEMO_ROOT / "elements"
OUTPUT = DEMO_ROOT / "market-20-element-parallax-preview.mp4"
ELEMENT_COUNT = 20


def _components(depth: np.ndarray) -> list[tuple[float, float, np.ndarray]]:
    """Return object-like, non-overlapping regions cut along depth discontinuities."""
    height, width = depth.shape
    sample = depth[::2, ::2].reshape(-1, 1).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.12)
    _, _, centres = cv2.kmeans(sample, 14, None, criteria, 5, cv2.KMEANS_PP_CENTERS)
    centres = np.sort(centres.reshape(-1))
    boundaries = [(a + b) / 2 for a, b in zip(centres[:-1], centres[1:])]
    labels = np.digitize(depth, boundaries)
    total = height * width
    found: list[tuple[float, float, np.ndarray]] = []
    kernel = np.ones((3, 3), np.uint8)
    for band in range(len(centres)):
        mask = (labels == band).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        count, components, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        for component in range(1, count):
            area = int(stats[component, cv2.CC_STAT_AREA])
            if area < total * 0.0012 or area > total * 0.16:
                continue
            region = components == component
            mean_depth = float(depth[region].mean())
            x, y, w, h = (int(stats[component, key]) for key in (
                cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT
            ))
            # Prefer visible object-sized regions over long, thin quantisation strips.
            compactness = area / max(1, w * h)
            edge_bonus = 1.0 + 0.25 * min(1.0, compactness / 0.45)
            foreground_bonus = 0.72 + 0.55 * mean_depth
            score = area * edge_bonus * foreground_bonus
            found.append((score, mean_depth, region))
    return found


def build_elements() -> parallax.Layers:
    source = cv2.imread(str(SOURCE), cv2.IMREAD_COLOR)
    depth8 = cv2.imread(str(SOURCE_DEPTH), cv2.IMREAD_GRAYSCALE)
    if source is None or depth8 is None:
        raise RuntimeError("The market keyframe or depth map is missing")
    depth = cv2.resize(depth8, (source.shape[1], source.shape[0]), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
    candidates = sorted(_components(depth), key=lambda item: item[0], reverse=True)

    # Keep regions distributed around the frame instead of allowing one large
    # depth band to consume all twenty slots.
    chosen: list[tuple[float, np.ndarray]] = []
    occupied_centres: list[tuple[float, float, float]] = []
    for _, mean_depth, region in candidates:
        ys, xs = np.nonzero(region)
        cx, cy = float(xs.mean() / depth.shape[1]), float(ys.mean() / depth.shape[0])
        area_share = float(region.mean())
        too_similar = any((cx - ox) ** 2 + (cy - oy) ** 2 < 0.0015 and abs(mean_depth - od) < 0.06 for ox, oy, od in occupied_centres)
        if too_similar:
            continue
        chosen.append((mean_depth, region))
        occupied_centres.append((cx, cy, mean_depth))
        if len(chosen) == ELEMENT_COUNT:
            break
    if len(chosen) != ELEMENT_COUNT:
        raise RuntimeError(f"Only {len(chosen)} usable element regions were found")

    chosen.sort(key=lambda item: item[0])
    union = np.zeros(depth.shape, np.uint8)
    for _, region in chosen:
        union[region] = 1
    ring = max(2, round(source.shape[1] / 450))
    hidden = cv2.dilate(union, np.ones((2 * ring + 1, 2 * ring + 1), np.uint8)).astype(bool)
    background = parallax._paint_in(source, hidden)

    DEMO_IMAGE.parent.mkdir(parents=True, exist_ok=True)
    ELEMENT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE, DEMO_IMAGE)
    cv2.imwrite(str(ELEMENT_DIR / "background.png"), background)
    pictures: list[np.ndarray] = [background]
    depths: list[float] = [0.03]
    manifest = []
    for index, (mean_depth, region) in enumerate(chosen, start=1):
        hard = region.astype(np.uint8) * 255
        alpha = cv2.GaussianBlur(hard, (0, 0), 0.85)
        alpha[hard == 255] = np.maximum(alpha[hard == 255], 245)
        rgba = np.dstack([source, alpha])
        name = f"element_{index:02d}.png"
        cv2.imwrite(str(ELEMENT_DIR / name), rgba)
        premultiplied = np.dstack([
            source.astype(np.float32) * (alpha.astype(np.float32) / 255.0)[..., None],
            alpha.astype(np.float32),
        ])
        pictures.append(np.clip(premultiplied, 0, 255).astype(np.uint8))
        depths.append(mean_depth)
        ys, xs = np.nonzero(region)
        manifest.append({
            "file": name,
            "depth": round(mean_depth, 4),
            "pixels": int(region.sum()),
            "bounds": [int(xs.min()), int(ys.min()), int(xs.max() + 1), int(ys.max() + 1)],
        })
    (ELEMENT_DIR / "manifest.json").write_text(json.dumps({"elements": manifest}, indent=2), encoding="utf-8")
    return parallax.Layers(pictures, depths, float(np.median(depths)))


def render(layers: parallax.Layers) -> None:
    config = get_config()
    raw = OUTPUT.with_name("market-20-element-parallax-preview.raw.mp4")
    original_loader = parallax.authored_layers
    parallax.authored_layers = lambda image: layers if image == DEMO_IMAGE else original_loader(image)
    try:
        parallax.render(
            DEMO_IMAGE,
            1920,
            1080,
            10 * 30,
            raw,
            ffmpeg=config.ffmpeg_executable,
            look="eq=contrast=1.045:saturation=1.07:brightness=-0.003,unsharp=5:5:0.3:5:5:0",
            fps=30,
            intensity=0.78,
            style="arc",
            direction=-1,
            ambient="dust",
            strength=1.45,
        )
    finally:
        parallax.authored_layers = original_loader
    subprocess.run(
        [
            config.ffmpeg_executable, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(raw), "-f", "lavfi", "-t", "10", "-i", "anullsrc=r=48000:cl=stereo",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart", str(OUTPUT),
        ],
        check=True,
    )
    raw.unlink(missing_ok=True)


if __name__ == "__main__":
    layers = build_elements()
    print(f"Built {len(layers.pictures) - 1} independent RGBA elements", flush=True)
    render(layers)
    print(OUTPUT)
