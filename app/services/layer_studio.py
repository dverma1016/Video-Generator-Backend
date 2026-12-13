"""Layer-by-layer pictures for the depth (parallax) camera.

One scene is made as separate pieces, the way anime backgrounds are built, and there are as many layers as the scene needs (2 to 8):
  background.png  an opaque empty place (no people)                       -> moves least
  figure_N.png    each separate figure or object, cut out, with a soft shadow, at its own depth (0 to 3 of them)
  near_N.png      a framing element drawn in code (tall grass, a leafy branch), blurred   -> moves most (0 to 2 of them)
  layers.json     the order, names and depths of the plates (read by parallax_plan.plate_manifest)
All are 8-bit PNGs on the keyframe's canvas; `images/<beat>.jpg` is their composite. `parallax.authored_layers` renders from them directly.
Pictures come from Cloudflare flux-1-schnell (free, about 100 neurons each; it only makes 1024x1024, so a 16:9 scene is a crop of it) and the cut-outs are made
on this computer by rembg (`isnet-anime` model, free, no key). See docs/PARALLAX_WORKFLOW.md and docs/LAYERS.md."""
from __future__ import annotations

import base64
import json
import threading
import time
from pathlib import Path

import cv2
import httpx
import numpy as np
from pydantic import BaseModel

from .cloudflare_images import ImageFlagged, ImageQuotaExhausted

SCHNELL = "@cf/black-forest-labs/flux-1-schnell"
CUTOUT_MODEL = "isnet-anime"
WHITE = "isolated on a plain pure white background, no scenery, no ground, no shadow, no text"


MAX_FIGURES = 3
MAX_NEAR = 2


class Figure(BaseModel):
    what: str  # one separate figure or object, complete and described on its own (who, clothes, pose); drawn alone, then cut out
    side: str = "center"  # left | center | right
    size: float = 0.5  # share of the picture height (a standing person near the camera 0.6-0.7, far away 0.2-0.35)
    depth: float = 0.48  # 0.2 far, 0.48 in the middle, 0.7 near the camera


class Plan(BaseModel):
    background: str  # the place only: no people, no animals, no foreground objects
    figures: list[Figure] = []  # as many separate figures as the scene needs (0 for a pure landscape), at most MAX_FIGURES
    near: list[str] = []  # framing elements close to the camera: "grass" and/or "branch" (at most MAX_NEAR)


class Schnell:
    def __init__(self, account_id: str, token: str) -> None:
        if not account_id or not token:
            raise RuntimeError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are empty in .env")
        self.url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{SCHNELL}"
        self.headers = {"Authorization": f"Bearer {token}"}

    def square(self, prompt: str, seed: int | None = None) -> np.ndarray:
        """One 1024x1024 picture (BGR). Quota and filter problems raise the same errors as the other picture makers."""
        last = ""
        for attempt in range(5):
            body = {"prompt": prompt[:2000], "steps": 8}  # this model rejects "seed"
            try:
                response = httpx.post(self.url, headers=self.headers, json=body, timeout=180)
            except httpx.HTTPError as exc:
                last = str(exc)
                time.sleep(5 * (attempt + 1))
                continue
            text = response.text[:500]
            if response.status_code == 200:
                data = base64.b64decode((response.json().get("result") or {}).get("image") or "")
                image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if len(data) > 5000 else None
                if image is not None:
                    return image
                last = "no picture in the answer"
                continue
            compact = text.replace(" ", "")
            if "daily free allocation" in text or '"code":4006' in compact or '"code":3036' in compact:
                raise ImageQuotaExhausted("Cloudflare's free daily limit for pictures is used up; it resets at 00:00 UTC (05:30 India time)")
            if '"code":3030' in compact or "flagged" in text.lower():
                raise ImageFlagged("Cloudflare's safety filter blocked this picture: " + text[:160])
            if response.status_code in (401, 403):
                raise RuntimeError("Cloudflare rejected the token: " + text[:200])
            last = f"{response.status_code}: {text[:160]}"
            time.sleep(6 * (attempt + 1))
        raise RuntimeError(f"flux-1-schnell failed: {last}")


def fit_canvas(square: np.ndarray, width: int, height: int, focus_y: float = 0.5) -> np.ndarray:
    """The wide (or tall) part of a square picture, scaled to the canvas. A 16:9 scene keeps 56% of the square's height."""
    side = square.shape[0]
    if width >= height:
        crop_w, crop_h = side, min(side, round(side * height / width))
    else:
        crop_h, crop_w = side, min(side, round(side * width / height))
    y0 = int((side - crop_h) * focus_y)
    x0 = (side - crop_w) // 2
    piece = square[y0:y0 + crop_h, x0:x0 + crop_w]
    scale = max(width / piece.shape[1], height / piece.shape[0])
    resized = cv2.resize(piece, (round(piece.shape[1] * scale), round(piece.shape[0] * scale)), interpolation=cv2.INTER_LANCZOS4)
    y, x = (resized.shape[0] - height) // 2, (resized.shape[1] - width) // 2
    out = resized[y:y + height, x:x + width]
    blur = cv2.GaussianBlur(out, (0, 0), 1.2)  # an upscaled picture: a light sharpen keeps the outlines crisp
    return cv2.addWeighted(out, 1.6, blur, -0.6, 0)


_session = None
_cut_lock = threading.Lock()  # one cut at a time: the onnx session is shared by the picture workers


def cut_out(picture: np.ndarray) -> np.ndarray:
    """BGRA cut-out of the main figure on a plain background (local rembg, isnet-anime)."""
    global _session
    from rembg import new_session, remove

    with _cut_lock:
        if _session is None:
            _session = new_session(CUTOUT_MODEL)
        rgba = np.asarray(remove(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB), session=_session, post_process_mask=True))
    out = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA)
    alpha = out[..., 3]
    _, hard = cv2.threshold(alpha, 24, 255, cv2.THRESH_BINARY)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(hard)
    if count > 1:  # keep the main piece and the pieces close in size to it (a hand, a held tool); drop specks
        biggest = stats[1:, cv2.CC_STAT_AREA].max()
        keep = np.zeros_like(alpha)
        for label in range(1, count):
            if stats[label, cv2.CC_STAT_AREA] >= 0.03 * biggest:
                keep[labels == label] = 255
        keep = cv2.dilate(keep, np.ones((5, 5), np.uint8))
        out[..., 3] = cv2.min(alpha, keep)
    return out


def _dark_tone(background: np.ndarray) -> tuple[int, int, int]:
    """A deep shade for the near layers: the scene's darkest tenth, warmed towards the scene's overall colour so it belongs to the picture."""
    grey = cv2.cvtColor(background, cv2.COLOR_BGR2GRAY).reshape(-1)
    flat = background.reshape(-1, 3)
    dark = flat[grey <= np.percentile(grey, 12)].mean(axis=0)
    warm = flat.mean(axis=0) * 0.3
    return tuple(int(c) for c in (dark * 0.6 + warm * 0.4) * 0.85)


def _blade(layer: np.ndarray, x: float, base_y: float, height: float, lean: float, width: float, colour: tuple[int, int, int]) -> None:
    """One tapered, curved grass blade (a thin polygon that narrows to a point)."""
    steps = 14
    left, right = [], []
    for i in range(steps + 1):
        t = i / steps
        cx = x + lean * t * t * height
        cy = base_y - height * t
        half = width * (1 - t) ** 0.8 / 2
        left.append((cx - half, cy))
        right.append((cx + half, cy))
    polygon = np.array(left + right[::-1], np.float32)
    cv2.fillPoly(layer, [np.round(polygon * 4).astype(np.int32)], (*colour, 255), cv2.LINE_AA, shift=2)


def grass_layer(width: int, height: int, background: np.ndarray, seed: int = 7) -> np.ndarray:
    """Dark tall grass along the bottom edge, thicker at the sides, out of focus: the classic anime near layer."""
    rng = np.random.default_rng(seed)
    layer = np.zeros((height, width, 4), np.uint8)
    colour = _dark_tone(background)
    for _ in range(170):
        x = rng.uniform(-0.02, 1.02) * width
        edge = abs(x / width - 0.5) * 2  # 0 in the middle, 1 at the sides
        h = height * rng.uniform(0.05, 0.12 + 0.2 * edge ** 1.5)
        _blade(layer, x, height * 1.02, h, rng.uniform(-0.35, 0.35), rng.uniform(0.006, 0.014) * width, tuple(int(c * rng.uniform(0.8, 1.2)) for c in colour))
    return cv2.GaussianBlur(layer, (0, 0), 2.4)


def _leaf(layer: np.ndarray, x: float, y: float, angle: float, length: float, colour: tuple[int, int, int]) -> None:
    """One pointed leaf (two curved sides meeting in a tip) on a short stalk."""
    width = length * 0.34
    pts = []
    for t in np.linspace(0, 1, 9):
        pts.append((t * length, width * np.sin(np.pi * t) ** 0.9))
    pts += [(t * length, -width * np.sin(np.pi * t) ** 0.9) for t in np.linspace(1, 0, 9)]
    ca, sa = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    poly = np.array([(x + px * ca - py * sa, y + px * sa + py * ca) for px, py in pts], np.float32)
    cv2.fillPoly(layer, [np.round(poly * 4).astype(np.int32)], (*colour, 255), cv2.LINE_AA, shift=2)


def branch_layer(width: int, height: int, background: np.ndarray, seed: int = 7, side: str = "right") -> np.ndarray:
    """A dark leafy branch reaching in from the top corner (a main limb, twigs, pointed leaves), out of focus."""
    rng = np.random.default_rng(seed)
    layer = np.zeros((height, width, 4), np.uint8)
    colour = _dark_tone(background)
    sign = 1 if side == "right" else -1
    ox = width * (1.04 if sign > 0 else -0.04)
    limb = [(ox, -height * 0.04)]
    for i in range(1, 9):
        t = i / 8
        limb.append((ox - sign * t * width * 0.40, height * (-0.04 + 0.30 * t ** 1.15) + rng.uniform(-6, 6)))
    thick = max(4, int(width * 0.007))
    for index, ((x1, y1), (x2, y2)) in enumerate(zip(limb, limb[1:])):
        cv2.line(layer, (int(x1), int(y1)), (int(x2), int(y2)), (*colour, 255), max(2, thick - index // 2), cv2.LINE_AA)
    for index, (x, y) in enumerate(limb[1:], start=1):
        for twig in range(2):  # twigs leave the limb downwards and backwards, each carrying leaves
            angle = (90 + sign * rng.uniform(-10, 40)) if twig == 0 else (90 - sign * rng.uniform(5, 50))
            length = rng.uniform(0.04, 0.09) * width
            tx, ty = x + np.cos(np.radians(angle)) * length, y + np.sin(np.radians(angle)) * length
            cv2.line(layer, (int(x), int(y)), (int(tx), int(ty)), (*colour, 255), max(2, thick // 2), cv2.LINE_AA)
            for leaf in range(4):
                lx, ly = x + (tx - x) * leaf / 3, y + (ty - y) * leaf / 3
                _leaf(layer, lx, ly, angle + rng.uniform(-70, 70) * (1 if leaf % 2 else -1), rng.uniform(0.035, 0.06) * width, tuple(int(c * rng.uniform(0.8, 1.2)) for c in colour))
    return cv2.GaussianBlur(layer, (0, 0), 2.6)


def _tight(cut: np.ndarray) -> np.ndarray | None:
    ys, xs = np.nonzero(cut[..., 3] > 24)
    if len(xs) < 400:
        return None
    return cut[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def has_box_edge(cut: np.ndarray) -> bool:
    """True when the cut-out still carries a rectangular piece of the picture's own background (a straight edge a quarter of the figure's size or longer):
    the model sometimes paints clouds or smoke behind the figure and the cut-out keeps them as a box."""
    alpha = np.pad((cut[..., 3] > 128).astype(np.uint8), 3)  # padded: a box touching the crop's border still has edges
    edge = alpha - cv2.erode(alpha, np.ones((3, 3), np.uint8))
    length = max(40, int(0.22 * max(alpha.shape)))
    straight = sum(int(cv2.morphologyEx(edge, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, shape)).sum()) for shape in ((length, 1), (1, length)))
    return straight >= length


def _match_colour(cut: np.ndarray, background: np.ndarray, amount: float = 0.3) -> np.ndarray:
    """Pull the cut-out's average colour a little towards the place it stands in, so the two do not look pasted together."""
    lab_c = cv2.cvtColor(cut[..., :3], cv2.COLOR_BGR2LAB).astype(np.float32)
    lab_b = cv2.cvtColor(background, cv2.COLOR_BGR2LAB).astype(np.float32)
    mask = cut[..., 3] > 24
    if mask.sum() < 100:
        return cut
    shift = (lab_b.reshape(-1, 3).mean(axis=0) - lab_c[mask].mean(axis=0)) * amount
    lab_c += shift
    out = cut.copy()
    out[..., :3] = cv2.cvtColor(np.clip(lab_c, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    return out


def _place(canvas_w: int, canvas_h: int, piece: np.ndarray, height_share: float, centre_share: float, bottom: float = 0.96, max_width: float = 0.8) -> tuple[np.ndarray, np.ndarray]:
    """Put the piece on a transparent canvas. Returns (BGRA canvas, its alpha)."""
    scale = min(canvas_h * height_share / piece.shape[0], canvas_w * max_width / piece.shape[1])
    resized = cv2.resize(piece, (max(1, round(piece.shape[1] * scale)), max(1, round(piece.shape[0] * scale))), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    h, w = resized.shape[:2]
    centre = centre_share * canvas_w
    x0 = int(min(max(0, centre - w / 2), canvas_w - w))
    y0 = int(min(max(0, canvas_h * bottom - h), canvas_h - h))
    layer = np.zeros((canvas_h, canvas_w, 4), np.uint8)
    layer[y0:y0 + h, x0:x0 + w] = resized
    return layer, layer[..., 3]


def _shadow(layer: np.ndarray) -> np.ndarray:
    """A soft contact shadow under the figure, drawn into the same layer behind it."""
    alpha = layer[..., 3]
    ys, xs = np.nonzero(alpha > 24)
    if len(xs) == 0:
        return layer
    foot, width = ys.max(), xs.max() - xs.min()
    shadow = np.zeros(alpha.shape, np.float32)
    cv2.ellipse(shadow, (int((xs.min() + xs.max()) / 2), int(foot - 4)), (max(8, int(width * 0.42)), max(5, int(width * 0.07))), 0, 0, 360, 1.0, -1)
    shadow = cv2.GaussianBlur(shadow, (0, 0), max(4, width * 0.03)) * 0.42
    out = layer.copy()
    own = alpha.astype(np.float32) / 255.0
    out[..., 3] = (np.clip(shadow * (1 - own) + own, 0, 1) * 255).astype(np.uint8)  # straight (not premultiplied) colours: shadow pixels are black
    return out


def _composite(background: np.ndarray, layers: list[np.ndarray]) -> np.ndarray:
    out = background.astype(np.float32)
    for layer in layers:
        alpha = layer[..., 3:4].astype(np.float32) / 255.0
        out = out * (1 - alpha) + layer[..., :3].astype(np.float32) * alpha  # straight colours
    return np.clip(out, 0, 255).astype(np.uint8)


def decompose(providers, beat: dict, look: str) -> Plan:
    from .llm import ask_json

    raw = ask_json(
        providers,
        "You split ONE picture of a video into the layers an anime background artist would paint, as many as the scene really needs. You get the scene description. Return JSON with: "
        "`background`: the place only, as one dense English sentence (setting, terrain, buildings, sky, light, mood); it must NOT contain any person, animal, vehicle or foreground object; "
        f"`figures`: the separate figures or objects that stand IN FRONT of the place (people, an animal, a cart, a boat, a signpost), 0 to {MAX_FIGURES} of them, most important first; 0 for a pure landscape; "
        "each has `what` (one English sentence describing only that figure: who, age, clothes, pose, expression), `side` (left, center or right), `size` (share of the picture height: 0.55-0.7 for a person near the camera, 0.2-0.35 far away, 0.3 for a small object) "
        "and `depth` (0.2 far from the camera, 0.48 in the middle, 0.7 near); several figures stand at DIFFERENT depths and sides so they overlap naturally; "
        f"`near`: up to {MAX_NEAR} framing elements very close to the camera, each exactly \"grass\" (tall grass blades along the bottom) or \"branch\" (a leafy branch from a top corner); [] when the frame should stay open. "
        f"The look of the video: {look}. Keep the era of the scene (no modern objects in the distant past).",
        f"{beat.get('image_prompt', '')} (narration: {beat.get('text', '')})",
        Plan.model_json_schema(),
    )
    plan = Plan.model_validate_json(raw)
    plan.figures = [item for item in plan.figures if item.what.strip()][:MAX_FIGURES]
    plan.near = [("branch" if "branch" in item.lower() or "leaf" in item.lower() else "grass") for item in plan.near][:MAX_NEAR]
    return plan


_SIDE_SLOTS = {"left": (0.27, 0.42, 0.12), "center": (0.5, 0.38, 0.62), "right": (0.73, 0.58, 0.88)}


def _centres(figures: list[Figure]) -> list[float]:
    """Where each figure stands across the picture: its own side, moved over when another figure already stands there."""
    taken: list[float] = []
    for item in figures:
        for slot in _SIDE_SLOTS.get(item.side, _SIDE_SLOTS["center"]):
            if all(abs(slot - other) >= 0.15 for other in taken):
                taken.append(slot)
                break
        else:
            taken.append(_SIDE_SLOTS["center"][0])
    return taken


def make_scene(root: Path, number: int, plan: Plan, look: str, client, width: int = 1920, height: int = 1080, seed: int = 7, subject_client=None) -> dict:
    """Make every layer of one beat and their composite under `root` (images/beat_NNN.jpg and parallax/beat_NNN/*.png + layers.json). Returns what was made.
    `client.square(prompt, seed)` draws the place and the extra figures; `subject_client` (default: the same) draws the FIRST figure alone on white (it may use reference pictures of a character)."""
    name = f"beat_{number:03d}"
    folder = root / "parallax" / name
    folder.mkdir(parents=True, exist_ok=True)
    for old in [*folder.glob("*.png"), folder / "layers.json"]:  # plates of an earlier version of this picture must not survive
        old.unlink(missing_ok=True)
    (root / "images").mkdir(parents=True, exist_ok=True)
    background = fit_canvas(client.square(f"{look} Wide establishing view of an empty place, no people, no animals, no characters. {plan.background}", seed), width, height)
    rows: list[tuple[float, str, str, np.ndarray]] = []  # (depth, file, name, BGRA plate)
    figures = plan.figures[:MAX_FIGURES]
    for index, (figure, centre) in enumerate(zip(figures, _centres(figures))):
        depth = min(0.75, max(0.15, figure.depth))
        picture = (subject_client or client) if index == 0 else client
        cut = None
        for attempt in range(3):  # a cut-out that kept a box of painted background is drawn again, with a stricter order
            strict = " Nothing else in the picture: no clouds, no smoke, no sky, no frame, no border, no background elements." if attempt else ""
            raw = picture.square(f"{look} {figure.what} Full body, the whole figure visible and centered, {WHITE}.{strict}", seed + 1 + index + 7 * attempt)
            cut = _tight(cut_out(raw))
            if cut is not None and not has_box_edge(cut):
                break
            cut = None
        if cut is None:
            continue
        share = min(0.75, max(0.15, min(figure.size, 0.25 + depth * 0.6)))
        placed, _ = _place(width, height, _match_colour(cut, background), share, centre, bottom=0.80 + 0.2 * depth)  # farther figures stand higher up the ground
        rows.append((depth, f"figure_{len(rows) + 1}.png", figure.what.strip().rstrip(".")[:48], _shadow(placed)))
    side = figures[0].side if figures else "center"
    for index, kind in enumerate(plan.near[:MAX_NEAR]):
        if kind == "branch":
            rows.append((0.8, f"near_{index + 1}.png", "Leafy branch", branch_layer(width, height, background, seed + 10 + index, "left" if side == "right" else "right")))
        else:
            rows.append((0.92, f"near_{index + 1}.png", "Tall grass", grass_layer(width, height, background, seed + 10 + index)))
    rows.sort(key=lambda row: row[0])
    cv2.imwrite(str(folder / "background.png"), background)
    for depth, file, _, plate in rows:
        cv2.imwrite(str(folder / file), plate)
    manifest = [{"file": "background.png", "name": "Background", "depth": 0.05}] + [{"file": file, "name": label, "depth": round(depth, 2)} for depth, file, label, _ in rows]
    (folder / "layers.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    keyframe = _composite(background, [plate for *_, plate in rows])
    cv2.imwrite(str(root / "images" / f"{name}.jpg"), keyframe, [cv2.IMWRITE_JPEG_QUALITY, 94])
    (folder / "plan.json").write_text(json.dumps({**plan.model_dump(), "look": look, "seed": seed}, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"layers": len(manifest), "figures": sum(1 for _, file, *_ in rows if file.startswith("figure")), "near": sum(1 for _, file, *_ in rows if file.startswith("near"))}
