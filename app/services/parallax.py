"""Parallax (2.5D) camera for a still picture, built from real layers.

How it works (all free, on this computer, no API key):
 1. A depth model (Depth Anything V2 Small, run at high resolution) says what is near and what is far. The map is then snapped to the
    picture's own outlines (guided filter), so the edges of people and buildings are crisp.
 2. The picture is cut into a few depth layers (far to near). Behind every near layer the part it hides is painted in (inpainting),
    so when the camera moves nothing smears and nothing tears: a thing that moves away from the front reveals real background.
 3. The camera glides: every layer moves as a whole (no stretching of the drawing), the near layers more than the far ones,
    with a small dolly (the near layers also grow a little more). That is what a real camera does.

Every function here may raise: the video editor catches it and renders the shot with its normal camera move, so a problem here never stops a video.
"""
import json
import math
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np

from .parallax_plan import plate_files, plate_manifest

DEPTH_MODEL = "depth-anything/Depth-Anything-V2-Small-hf"
DEPTH_SIDE = 1022  # longest side the depth model looks at (a multiple of 14); the old 518 gave a blurry map that made edges rubbery
DEPTH_VERSION = "d2"
LAYER_COUNT = 6
FULL_SHIFT = 0.026  # how far (share of the frame width) the nearest layer slides against the farthest one over a shot, at strength 1
FILL_SCALE = 0.5  # the hidden parts are painted in at this share of the picture size, then stretched back

_model = None
_processor = None
_model_lock = threading.Lock()
_infer_lock = threading.Lock()
_depth_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
_layer_cache: "OrderedDict[tuple, Layers]" = OrderedDict()
_layer_lock = threading.Lock()


def depth_path(image: Path) -> Path:
    """Where the depth map of a project picture is kept: <project>/parallax/<picture name>.d2.png"""
    return image.parent.parent / "parallax" / f"{image.stem}.{DEPTH_VERSION}.png"


def _load_model():
    global _model, _processor
    with _model_lock:
        if _model is None:
            from transformers import AutoImageProcessor, AutoModelForDepthEstimation

            _processor = AutoImageProcessor.from_pretrained(DEPTH_MODEL)
            _model = AutoModelForDepthEstimation.from_pretrained(DEPTH_MODEL).eval()
        return _processor, _model


def _guided(guide: np.ndarray, source: np.ndarray, radius: int, eps: float) -> np.ndarray:
    """Edge-aware smoothing: `source` keeps its values but its edges snap to the edges of `guide` (both float32, 0..1)."""
    size = (2 * radius + 1, 2 * radius + 1)
    mean_g = cv2.boxFilter(guide, -1, size)
    mean_s = cv2.boxFilter(source, -1, size)
    covariance = cv2.boxFilter(guide * source, -1, size) - mean_g * mean_s
    variance = cv2.boxFilter(guide * guide, -1, size) - mean_g * mean_g
    a = covariance / (variance + eps)
    b = mean_s - a * mean_g
    return cv2.boxFilter(a, -1, size) * guide + cv2.boxFilter(b, -1, size)


def make_depth(image: Path) -> Path:
    """The depth map of the picture (white = near, black = far), made once and reused."""
    target = depth_path(image)
    with _guard:
        lock = _depth_locks.setdefault(str(target), threading.Lock())
    with lock:
        if target.is_file() and target.stat().st_size > 0 and target.stat().st_mtime_ns >= image.stat().st_mtime_ns:
            return target
        import torch
        from PIL import Image

        processor, model = _load_model()
        with Image.open(image) as picture:
            rgb = picture.convert("RGB")
        scale = DEPTH_SIDE / max(rgb.size)
        width, height = max(14, round(rgb.width * scale / 14) * 14), max(14, round(rgb.height * scale / 14) * 14)
        inputs = processor(images=rgb.resize((width, height), Image.LANCZOS), return_tensors="pt", do_resize=False)
        with _infer_lock, torch.no_grad():  # one picture at a time through the model: it already uses every core
            depth = model(**inputs).predicted_depth[0].numpy().astype(np.float32)
        depth = cv2.resize(depth, rgb.size, interpolation=cv2.INTER_CUBIC)
        low, high = np.percentile(depth, 2), np.percentile(depth, 98)
        depth = np.clip((depth - low) / max(1e-6, high - low), 0.0, 1.0)
        guide = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
        depth = np.clip(_guided(guide, depth, radius=5, eps=2e-4), 0.0, 1.0)  # the map's edges now follow the drawing's outlines
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f"{target.stem}.part.png")
        cv2.imwrite(str(part), (depth * 255).astype(np.uint8))
        part.replace(target)
        return target


class Layers:
    """The picture cut into depth layers, far to near: premultiplied BGRA pictures (the hidden parts painted in) and each layer's mean depth."""

    def __init__(self, pictures: list[np.ndarray], depths: list[float], reference: float) -> None:
        self.pictures = pictures
        self.depths = depths
        self.reference = reference  # the depth the camera "looks at": it stays still, nearer layers move one way, farther ones the other


def _thresholds(depth: np.ndarray, count: int) -> list[float]:
    sample = depth[::3, ::3].reshape(-1, 1).astype(np.float32)
    if float(sample.std()) < 0.03:
        raise RuntimeError("The picture has almost no depth")
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.2)
    _, _, centers = cv2.kmeans(sample, count, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    centers = np.sort(centers.reshape(-1))
    cuts = [float((a + b) / 2) for a, b in zip(centers[:-1], centers[1:]) if b - a > 0.04]
    if not cuts:
        raise RuntimeError("The picture has almost no depth")
    return cuts


def _paint_in(picture: np.ndarray, hidden: np.ndarray) -> np.ndarray:
    """Paint the hidden region (what a nearer layer covers) from the pixels around it, so a layer that is uncovered shows real background."""
    if not hidden.any():
        return picture
    small_size = (max(8, round(picture.shape[1] * FILL_SCALE)), max(8, round(picture.shape[0] * FILL_SCALE)))
    small = cv2.resize(picture, small_size, interpolation=cv2.INTER_AREA)
    mask = cv2.resize(hidden.astype(np.uint8) * 255, small_size, interpolation=cv2.INTER_NEAREST)
    filled = cv2.inpaint(small, mask, 3, cv2.INPAINT_TELEA)
    filled = cv2.resize(filled, (picture.shape[1], picture.shape[0]), interpolation=cv2.INTER_CUBIC)
    result = picture.copy()
    result[hidden] = filled[hidden]
    return result


def build_layers(image: Path, depth_file: Path) -> Layers:
    source = cv2.imread(str(image), cv2.IMREAD_COLOR)
    depth8 = cv2.imread(str(depth_file), cv2.IMREAD_GRAYSCALE)
    if source is None or depth8 is None:
        raise RuntimeError("The picture or its depth map could not be read")
    height, width = source.shape[:2]
    depth = cv2.resize(depth8, (width, height), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
    cuts = _thresholds(depth, LAYER_COUNT)
    guide = cv2.cvtColor(source, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    pictures: list[np.ndarray] = []
    depths: list[float] = []
    edges = [-1.0, *cuts, 2.0]
    ring = max(2, round(width / 400))  # the anti-aliased rim of a near shape is painted in too, so no dark outline stays behind
    for index in range(len(edges) - 1):
        low, high = edges[index], edges[index + 1]
        band = (depth > low) & (depth <= high) if index else depth <= high
        depths.append(float(depth[band].mean()) if band.any() else (max(low, 0.0) + min(high, 1.0)) / 2)
        if index == 0:
            alpha = np.ones((height, width), np.float32)
        else:
            alpha = np.clip(1.0 / (1.0 + np.exp(-(depth - low) / 0.012)), 0.0, 1.0)  # everything at this depth or nearer, with a soft edge
            alpha = np.clip(_guided(guide, alpha, radius=3, eps=1e-3), 0.0, 1.0)  # the layer's edge follows the drawing's outline
        nearer = depth > high
        hidden = cv2.dilate(nearer.astype(np.uint8), np.ones((2 * ring + 1, 2 * ring + 1), np.uint8)).astype(bool) if nearer.any() else nearer
        layer = _paint_in(source, hidden)
        premultiplied = np.dstack([layer.astype(np.float32) * alpha[..., None], alpha * 255.0])
        pictures.append(np.clip(premultiplied, 0, 255).astype(np.uint8))
    reference = float(np.percentile(depth, 50))
    return Layers(pictures, depths, reference)


def get_layers(image: Path, depth_file: Path) -> Layers:
    key = (str(image), image.stat().st_mtime_ns, depth_file.stat().st_mtime_ns)
    with _layer_lock:
        if key in _layer_cache:
            _layer_cache.move_to_end(key)
            return _layer_cache[key]
    layers = build_layers(image, depth_file)
    with _layer_lock:
        _layer_cache[key] = layers
        while len(_layer_cache) > 6:
            _layer_cache.popitem(last=False)
    return layers


def authored_layers(image: Path) -> Layers | None:
    """Load aligned plates from an artist or generator without running depth inference."""
    rows = plate_manifest(image)
    if not rows:
        return None
    files = [image.parent.parent / "parallax" / image.stem / row["file"] for row in rows]
    source = cv2.imread(str(image), cv2.IMREAD_COLOR)
    if source is None:
        raise ValueError("Cannot read the scene keyframe")
    pictures, depths = [], []
    for index, path in enumerate(files):
        plate = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if plate is None or plate.dtype != np.uint8 or plate.shape[:2] != source.shape[:2]:
            raise ValueError(f"{path.name} must be an 8-bit PNG on the keyframe canvas")
        if index == 0:
            if plate.ndim != 3 or (plate.shape[2] == 4 and (plate[..., 3] != 255).any()):
                raise ValueError("The background plate must be fully opaque")
            plate = cv2.cvtColor(plate[..., :3], cv2.COLOR_BGR2BGRA)
        else:
            if plate.ndim != 3 or plate.shape[2] != 4 or plate[..., 3].max() == 0 or plate[..., 3].min() != 0:
                raise ValueError(f"{path.name} must contain a cutout with a transparent alpha channel")
            plate[..., :3] = cv2.multiply(plate[..., :3], cv2.merge([plate[..., 3]] * 3), scale=1 / 255)
        pictures.append(plate)
        depths.append(rows[index]["depth"])
    return Layers(pictures, depths, 0.48)


# ---------------------------------------------------------------- what the picture is like (does it have real depth?)
def analyze(image: Path, depth_file: Path | None = None) -> dict:
    """How well the picture suits a parallax camera, from its depth map (kept beside it as .json): {'score' 0..1, 'spread', 'edges', 'layers', 'near', 'cx', 'cy', 'ground'}.
    A picture with a clear near subject, a calm far background and sharp shapes between them scores high; a flat picture, a close-up of a face or a floor scores low."""
    depth_file = depth_file or make_depth(image)
    cache = depth_file.with_suffix(".a2.json")  # a2: the score no longer uses the spread (the depth map is always stretched to 0..1, so it says nothing)
    if cache.is_file() and cache.stat().st_mtime_ns >= depth_file.stat().st_mtime_ns:
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    depth = cv2.imread(str(depth_file), cv2.IMREAD_GRAYSCALE)
    if depth is None:
        raise RuntimeError("The depth map could not be read")
    height, width = depth.shape
    scale = 160 / max(width, height)
    small = cv2.resize(depth, (max(8, round(width * scale)), max(8, round(height * scale))), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    spread = float(np.percentile(small, 95) - np.percentile(small, 5))
    gradient = np.hypot(cv2.Sobel(small, cv2.CV_32F, 1, 0), cv2.Sobel(small, cv2.CV_32F, 0, 1))
    edges = float((gradient > 0.35).mean())  # share of the picture where one shape stands clearly in front of another
    near = small > 0.7
    near_share = float(near.mean())
    ys, xs = np.nonzero(near)
    cx = float(xs.mean() / small.shape[1]) if len(xs) else 0.5
    cy = float(ys.mean() / small.shape[0]) if len(ys) else 0.5
    bins = np.histogram(small, bins=6, range=(0, 1))[0] / small.size
    layers = int((bins > 0.04).sum())
    third = max(1, small.shape[0] // 3)
    ground = float(small[-third:].mean() - small[:third].mean())  # near at the bottom, far at the top: a floor or a street
    band = 1.0 if 0.08 <= near_share <= 0.45 else 0.3  # a clear near subject, but not a picture filled by one thing
    score = 0.55 * min(1.0, edges / 0.12) + 0.15 * min(1.0, layers / 5) + 0.30 * band  # edges: many clear outlines between near and far shapes
    result = {"score": round(max(0.0, min(1.0, score)), 3), "spread": round(spread, 3), "edges": round(edges, 4), "layers": layers,
              "near": round(near_share, 3), "cx": round(cx, 3), "cy": round(cy, 3), "ground": round(ground, 3)}
    try:
        cache.write_text(json.dumps(result), encoding="utf-8")
    except OSError:
        pass
    return result


# ---------------------------------------------------------------- the camera moves (each one feels different)
STYLES: dict[str, dict] = {
    "truck": {"lateral": 1.0, "vertical": 0.0, "dolly": 0.0, "amp": 1.0},
    "arc": {"lateral": 0.9, "vertical": 0.32, "dolly": 0.045, "amp": 0.9},
    "dolly_in": {"lateral": 0.0, "vertical": 0.0, "dolly": 0.085, "amp": 0.7},
    "dolly_out": {"lateral": 0.0, "vertical": 0.0, "dolly": 0.085, "amp": 0.7},
    "rise": {"lateral": 0.0, "vertical": 1.0, "dolly": 0.0, "amp": 1.0},
    "drift": {"lateral": 0.45, "vertical": 0.22, "dolly": 0.012, "amp": 0.55},
}
STYLE_NAMES = tuple(STYLES)
LEGACY = {"pan_right": ("truck", 1), "pan_left": ("truck", -1), "push_in": ("dolly_in", 1), "pull_out": ("dolly_out", 1), "drift_up": ("rise", -1), "drift_down": ("rise", 1)}
AMBIENT = {  # (colour BGR, brightness, how many, rise speed per shot as a share of the frame height)
    "dust": ((215, 225, 235), 0.34, 38, 0.05),
    "embers": ((70, 150, 255), 0.55, 26, 0.22),
}


def _sprite(radius: float) -> np.ndarray:
    size = max(3, int(radius * 4) | 1)
    axis = np.arange(size, dtype=np.float32) - size // 2
    grid = np.hypot(*np.meshgrid(axis, axis))
    return np.clip(1.0 - grid / max(1.0, size / 2), 0.0, 1.0) ** 1.6


def _ambient_layer(kind: str, seed: int, width: int, height: int):
    """Soft specks that float in the air at different depths; near ones are bigger and move more. Returns draw(frame, progress, camera_shift_px) or None."""
    if kind not in AMBIENT:
        return None
    colour, brightness, count, rise = AMBIENT[kind]
    rng = np.random.default_rng(seed)
    specks = [(float(rng.random()), float(rng.random()), float(rng.random()), float(rng.uniform(-0.03, 0.03)), float(rng.uniform(0.5, 1.0))) for _ in range(count)]
    sprites: dict[int, np.ndarray] = {}
    unit = height / 1080

    def draw(frame: np.ndarray, progress: float, camera: float) -> None:
        for x0, y0, depth, drift, pace in specks:
            radius = (1.5 + 3.5 * depth) * unit
            key = round(radius * 2)
            sprite = sprites.setdefault(key, _sprite(key / 2 + 1))
            x = ((x0 + drift * progress) % 1.0) * width - camera * (depth - 0.4) * 0.9
            y = ((y0 - rise * pace * progress * (0.6 + depth)) % 1.0) * height
            half = sprite.shape[0] // 2
            left, top = int(x) - half, int(y) - half
            if left < 0 or top < 0 or left + sprite.shape[1] > width or top + sprite.shape[0] > height:
                continue
            region = frame[top:top + sprite.shape[0], left:left + sprite.shape[1]]
            glow = (sprite * (brightness * (0.5 + 0.5 * depth)))[..., None]
            region[:] = np.clip(region + glow * np.array(colour, np.float32) * 0.8, 0, 255).astype(np.uint8)

    return draw


def _eased(progress: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * min(max(progress, 0.0), 1.0))


def _camera_pose(style: str, time: float) -> tuple[float, float, float]:
    progress = _eased(time)
    sweep = 2 * progress - 1
    if style == "drift":
        breath = math.sin(math.pi * time) ** 2
        return breath, -breath, breath
    if style == "arc":
        return sweep, -(1 - sweep * sweep), progress
    if style == "rise":
        return 0.0, -sweep, 0.0
    if style == "truck":
        return sweep, 0.0, 0.0
    return 0.0, 0.0, progress if style == "dolly_in" else 1 - progress


def render(image: Path, width: int, height: int, frames: int, clip: Path, *, ffmpeg: str, look: str, fps: int, kind: str = "hold",
           intensity: float = 0.45, zoom: float = 1.0, focus_x: float = 0.5, focus_y: float = 0.5, depth_file: Path | None = None,
           strength: float | None = None, style: str = "", direction: int = 0, ambient: str = "") -> None:
    """Render the shot as a video: the picture seen by a gliding camera, the layers moving by their depth. `look` is the colour/finish filter chain.
    `style` is one of STYLE_NAMES (without it the older camera name in `kind` is turned into one), `direction` +1 / -1 is which way it goes, `ambient` is 'dust' or 'embers' (or empty)."""
    if strength is None:
        from ..config import get_config

        strength = float(get_config().explainer_parallax_strength)
    if style not in STYLES:
        style, legacy_direction = LEGACY.get(kind, ("drift", 1 if frames % 2 == 0 else -1))
        direction = direction or legacy_direction
    direction = 1 if direction >= 0 else -1
    plan = STYLES[style]
    try:
        layers = authored_layers(image)
    except ValueError as exc:
        print(f"Using estimated layers for {image.name}: {exc}", flush=True)
        layers = None
    if layers is None:
        layers = get_layers(image, depth_file or make_depth(image))
    source_height, source_width = layers.pictures[0].shape[:2]
    mood = max(0.15, min(1.0, intensity))
    gain = max(0.2, min(2.5, strength))
    travel = width * FULL_SHIFT * gain * plan["amp"] * (0.6 + 0.8 * mood)  # the nearest layer against the farthest, over the shot (output pixels)
    dolly = plan["dolly"] * gain
    spread = max(abs(depth - layers.reference) for depth in layers.depths) + 0.05
    margin = travel * spread / 2 + dolly * width * 0.5 + 6  # room on every side, so a moving layer never shows the edge of the picture

    cover = max(width / source_width, height / source_height)
    canvas_scale = cover * max(1.0, zoom) * (1 + 2 * margin / width)
    canvas_size = (round(source_width * canvas_scale), round(source_height * canvas_scale))
    canvas = [cv2.resize(picture, canvas_size, interpolation=cv2.INTER_CUBIC if canvas_scale > 1 else cv2.INTER_AREA) for picture in layers.pictures]
    centre_x = width / 2 + (canvas_size[0] - width) * focus_x
    centre_y = height / 2 + (canvas_size[1] - height) * focus_y
    specks = _ambient_layer(ambient, zlib_seed(image), width, height)

    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-vf", f"{look},fps={fps},format=yuv420p", "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-bf", "0", "-r", str(fps), "-an", str(clip),
    ]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        last = max(1, frames - 1)
        for index in range(frames):
            move_x, move_y, grow = _camera_pose(style, index / last)
            output = None
            for number, picture in enumerate(canvas):
                offset = layers.depths[number] - layers.reference  # near: positive, far: negative
                scale = 1.0 + dolly * (0.4 + 0.8 * layers.depths[number]) * grow
                shift_x = -direction * move_x * travel * plan["lateral"] * offset / 2
                shift_y = -direction * move_y * travel * plan["vertical"] * offset / 2
                matrix = np.float32([[scale, 0, width / 2 - scale * centre_x + shift_x], [0, scale, height / 2 - scale * centre_y + shift_y]])
                if number == 0:
                    output = cv2.warpAffine(picture[..., :3], matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                    continue
                moved = cv2.warpAffine(picture, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
                inverse = cv2.merge([255 - moved[..., 3]] * 3)
                output = cv2.add(cv2.multiply(output, inverse, scale=1 / 255), moved[..., :3])
            if specks:
                specks(output, index / last, -direction * move_x * travel * plan["lateral"])
            process.stdin.write(output.tobytes())
        process.stdin.close()
        error = process.stderr.read().decode("utf-8", "ignore")
        if process.wait() != 0:
            raise RuntimeError(f"ffmpeg stopped while rendering the parallax shot: {error[-200:]}")
    except OSError as exc:
        # Windows reports a broken stdin pipe as EINVAL when FFmpeg exits early.
        # Surface the encoder's error instead of losing the cause in the pipe error.
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        error = process.stderr.read().decode("utf-8", "ignore").strip()
        raise RuntimeError(f"ffmpeg stopped while rendering the parallax shot: {error[-600:] or exc}") from exc
    except Exception:
        process.kill()
        process.wait()
        raise
    finally:
        process.stderr.close()


def zlib_seed(image: Path) -> int:
    import zlib

    return zlib.crc32(image.name.encode()) & 0xFFFF
