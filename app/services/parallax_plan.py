"""Decides WHICH pictures get the parallax (depth) camera, and WHICH kind of move each one gets.

See backend/docs/PARALLAX.md. Modes: "auto" (only pictures where depth helps, capped by a share of the beats) and "all" (every still picture).
A writer can force a beat with `|| parallax: off | on | truck | arc | dolly_in | dolly_out | rise | drift` (stored as beat["parallax"]).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

CLOSE_FRAME = re.compile(r"\b(close[- ]?ups?|extreme close|macro|overhead|portrait|diagram|cutaway|map|infographic)\b", re.I)
DETAIL = re.compile(r"\b(face|eyes?|hands?|feet|foot|texture|text|detail)\b", re.I)
WIDE = re.compile(r"\b(wide|establishing|landscapes?|panorama|overlook|aerial)\b", re.I)
PLANES = re.compile(r"\b(foreground|midground|distant|background|vanishing point|layered composition|through the|behind the|framed by)\b", re.I)
REVEAL_PLANES = re.compile(r"\b(foreground|midground|distant|vanishing point|layered composition|framed by)\b", re.I)
SCENIC = re.compile(
    r"\b(?:seen|viewed|looking) (?:out )?(?:from|through|across|over|down)\b|"
    r"\b(?:valley|horizon|skyline|town market|market lane|village street|cropland)\b|"
    r"\b(?:wheat|grain) (?:field|rows?)\b|\b(?:field|patch) of (?:\w+ ){0,3}(?:grain|wheat)\b|"
    r"\b(?:clouds?|sky)\b.{0,80}\b(?:field|valley|hills)\b",
    re.I,
)
FLAT = re.compile(r"\b(stick[ -]?(?:figure|man)|flat (?:2d|vector)|split[ -](?:screen|composition)|collage|triptych|montage|caption|title card|end card|timeline|side by side|vignettes|varied (?:\w+ ){0,3}scenes)\b", re.I)
BUSY = re.compile(
    r"\b(crowds?|busy|market|traders?|festival|battle|army|many people|multiple people|several people|"
    r"groups? of people|town square|market stalls?|bazaar)\b",
    re.I,
)
TALL = re.compile(r"\b(tower|skyscraper|cliff|tall|mountain|tree|cathedral|spire|waterfall|from below|low angle|sky)\b", re.I)
FALLBACK = ("truck", "arc", "dolly_in", "drift", "dolly_out", "rise")
OVERRIDES = frozenset((*FALLBACK, "on", "off"))
THRESHOLD = 0.8
MIN_AUTO_SECONDS = 2.5
DEFAULT_SHARE = 0.25


def directive(beat: dict) -> str:
    value = str(beat.get("parallax", "")).strip().lower()
    return value if value in OVERRIDES else ""


LEGACY_DEPTHS = {"background": 0.05, "midground": 0.48, "foreground": 0.92}
MAX_PLATES = 8  # background + 7 more: more would only slow the render


def plate_manifest(image: Path) -> list[dict]:
    """The plates of a scene, far to near: [{'file', 'name', 'depth'}]. `layers.json` (any number of layers, written by layer_studio) wins;
    else the three fixed names background / midground / foreground. Empty when there is no background or no cut-out layer."""
    folder = image.parent.parent / "parallax" / image.stem
    entries: list[dict] = []
    manifest = folder / "layers.json"
    if manifest.is_file():
        try:
            rows = json.loads(manifest.read_text(encoding="utf-8"))
            entries = [{"file": str(row["file"]), "name": str(row.get("name") or Path(str(row["file"])).stem), "depth": min(1.0, max(0.0, float(row["depth"])))}
                       for row in rows if re.fullmatch(r"[a-z0-9_]+\.png", str(row.get("file", "")))]
        except (OSError, ValueError, KeyError, TypeError):
            entries = []
    if not entries:
        entries = [{"file": f"{name}.png", "name": name, "depth": depth} for name, depth in LEGACY_DEPTHS.items()]
    present = [row for row in entries if (folder / row["file"]).is_file()][:MAX_PLATES]
    background = [row for row in present if row["file"] == "background.png"]
    overlays = sorted((row for row in present if row["file"] != "background.png"), key=lambda row: row["depth"])
    return [*background, *overlays] if background and overlays else []


def plate_files(image: Path) -> tuple[Path, ...]:
    folder = image.parent.parent / "parallax" / image.stem
    return tuple(folder / row["file"] for row in plate_manifest(image))


def _text(beat: dict) -> str:
    return f"{beat.get('image_prompt', '')} {beat.get('text', '')}"


def _composition(text: str) -> bool:
    return bool(WIDE.search(text) or PLANES.search(text) or SCENIC.search(text))


def is_candidate(beat: dict, mode: str = "auto") -> bool:
    """Cheap check from the script alone (no depth map yet): could this beat's picture suit depth? Used to ask for layered pictures only where useful."""
    forced = directive(beat)
    if mode == "off" or forced == "off" or beat.get("media") in ("stock", "diagram"):
        return False
    if forced or mode == "all":
        return True
    text = str(beat.get("image_prompt", ""))
    if BUSY.search(text):
        return False  # many overlapping elements are hard to separate cleanly and look rubbery in depth motion
    if DETAIL.search(text) and not (beat.get("layers") or WIDE.search(text) or SCENIC.search(text) or REVEAL_PLANES.search(text)):
        return False  # a face or hands with a generic background are not a depth reveal
    return not (beat.get("flat_style") or FLAT.search(text) or CLOSE_FRAME.search(text)) and bool(beat.get("layers") or _composition(text))


def flat_style(setting: str) -> bool:
    return bool(FLAT.search(setting))


def _prior(beat: dict) -> float:
    text = str(beat.get("image_prompt", ""))
    score = 0.5
    if DETAIL.search(text):
        score -= 0.05  # an incidental face or hand is fine in a strong establishing composition
    if _composition(text):
        score += 0.12
    return score


def _has_clean_scenic_depth(beat: dict, info: dict) -> bool:
    """A wide scene can have distinct depth bands without many hard edges or a large near object."""
    text = str(beat.get("image_prompt", ""))
    return bool(WIDE.search(text) or SCENIC.search(text)) and (
        info.get("layers", 0) >= 5 and info.get("ground", 0) >= 0.4 and 0.06 <= info.get("edges", 0) <= 0.20
        and 0.05 <= info.get("near", 0) <= 0.35
    )


def _easy_to_layer(info: dict) -> bool:
    """Reject busy maps even when their raw depth score is high.

    Too many depth edges usually means crops, crowds or overlapping props; a
    very large near region means most of the frame would need inpainting. Both
    cases are safer and better-looking with the normal camera move.
    """
    return info.get("edges", 0.0) <= 0.22 and info.get("near", 0.2) <= 0.38


def _style_for(beat: dict, info: dict | None, previous: str, counter: int, vertical: bool) -> tuple[str, int]:
    text = _text(beat)
    forced = directive(beat)
    if forced in FALLBACK:
        return forced, 1 if forced == "rise" or counter % 2 == 0 else -1
    elif TALL.search(text) and (vertical or (info and info.get("ground", 0) < 0.1)):
        style = "rise"
    elif PLANES.search(text):
        style = "arc"
    elif WIDE.search(text) or SCENIC.search(text):
        style = "truck"
    elif beat.get("impact"):
        style = "dolly_in"
    elif beat.get("text", "").strip().endswith(("?", "؟")):
        style = "dolly_out"
    else:
        style = FALLBACK[counter % len(FALLBACK)]
    if style == previous:  # never the same move twice in a row
        style = next(item for item in FALLBACK[counter % len(FALLBACK):] + FALLBACK if item != previous)
    direction = 1 if style == "rise" or counter % 2 == 0 else -1
    if info and style in ("truck", "arc"):  # move away from the near mass so the near layer sweeps across the open side
        direction = 1 if info.get("cx", 0.5) < 0.5 else -1
    return style, direction


def _ambient(beat: dict) -> str:
    text = f"{beat.get('image_prompt', '')} {beat.get('layers', '')}"
    if re.search(r"\b(fire|torch|flame|burning|ember|candle|forge)\b", text, re.I):
        return "embers"
    if re.search(r"\b(dust|dusty|haze|fog|mist|smoke|smoky)\b", text, re.I):
        return "dust"
    return ""


def plan(beats: list[dict], images: dict[int, Path], mode: str = "auto", share: float = DEFAULT_SHARE, vertical: bool = False,
         analyzer=None, progress=None, durations: dict[int, float] | None = None) -> dict[int, dict]:
    """beats: flat beats (with 'number'). images: beat number -> picture Path. Returns {beat number: {'style','dir','ambient'}} for the beats that get depth.
    analyzer(path) -> dict as parallax.analyze (default: the real one; tests pass a fake)."""
    if mode == "off":
        return {}
    def analyze(path):
        from . import parallax

        return parallax.analyze(path)

    analyzer = analyzer or analyze
    chosen: dict[int, tuple[str, dict | None]] = {}
    scored: list[tuple[float, int, dict]] = []
    numbers = [beat["number"] for beat in beats]
    candidates = []
    for beat in beats:
        number = beat["number"]
        if number not in images or directive(beat) == "off" or beat.get("media") in ("stock", "diagram"):
            continue
        if mode == "all" or directive(beat) or plate_files(images[number]):
            chosen[number] = ("forced", None)
            continue
        duration = durations.get(number, 0) if durations is not None else MIN_AUTO_SECONDS
        if duration >= MIN_AUTO_SECONDS and is_candidate(beat):
            candidates.append((number, beat, duration))
    cap = math.ceil(max(0.0, min(1.0, share)) * len(beats))
    room = max(0, cap - len(chosen))
    # Depth inference is the costly part. Probe strong candidates first, with a bounded retry budget.
    candidates.sort(key=lambda item: (-_prior(item[1]), -item[2], item[0]))
    for number, beat, _ in candidates[:room * 2]:
        if progress:
            progress(number)
        try:
            info = analyzer(images[number])
        except Exception:  # no depth model: the beat simply keeps its normal camera move
            continue
        score = info["score"] + (_prior(beat) - 0.5) * 0.3
        if _easy_to_layer(info) and (score >= THRESHOLD or _has_clean_scenic_depth(beat, info)):
            scored.append((score, number, info))
    positions = {number: index for index, number in enumerate(numbers)}
    for _, number, info in sorted(scored, key=lambda item: -item[0]):
        if not room:
            break
        pos = positions[number]
        if any(neighbor in chosen for neighbor in numbers[max(0, pos - 1):pos + 2]):
            continue
        chosen[number] = ("auto", info)
        room -= 1
    result: dict[int, dict] = {}
    previous, counter = "", 0
    by_number = {beat["number"]: beat for beat in beats}
    for number in numbers:
        if number not in chosen:
            continue
        _, info = chosen[number]
        style, direction = _style_for(by_number[number], info, previous, counter, vertical)
        result[number] = {"style": style, "dir": direction, "ambient": _ambient(by_number[number])}
        previous, counter = style, counter + 1
    return result


def select_shots(shots: list) -> dict[int, object]:
    """Use the establishing shot of the beat once; derived close cuts keep their normal edit."""
    selected = {}
    for shot in shots:
        if not shot.video and shot.new_picture and not shot.punch_in:
            selected.setdefault(shot.beat, shot)
    return selected


def apply(shots: list, decisions: dict[int, dict], strength: float = 1.0) -> int:
    """Switch depth on for the shots of the chosen beats. Returns how many shots got it. The render key changes, so only those shots are rendered again."""
    count = 0
    for shot in select_shots(shots).values():
        decision = decisions.get(shot.beat)
        if not decision or shot.video:
            continue
        shot.parallax = True
        shot.parallax_style = decision["style"]
        shot.parallax_dir = decision["dir"]
        shot.ambient = decision["ambient"]
        paths = (shot.image, *plate_files(shot.image))
        signature = hashlib.blake2s(digest_size=5)
        for path in paths:
            if path.is_file():
                stat = path.stat()
                signature.update(f"{path.name}:{stat.st_size}:{stat.st_mtime_ns};".encode())
        signature.update(str(strength).encode())
        shot.render_key += f"px5{decision['style']}{'p' if decision['dir'] > 0 else 'n'}{decision['ambient']}{signature.hexdigest()}"
        count += 1
    return count


def direct(shots: list, beats: list[dict], *, mode: str, share: float, strength: float, vertical: bool = False) -> dict[int, dict]:
    targets = select_shots(shots)
    decisions = plan(beats, {n: shot.image for n, shot in targets.items()}, mode=mode, share=share, vertical=vertical,
                     durations={n: shot.duration for n, shot in targets.items()})
    apply(shots, decisions, strength)
    return decisions
