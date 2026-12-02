"""The recurring OBJECTS of a story (a spacecraft, a machine, a building): one fixed, correct look in every picture.

The script lists them (OBJECTS: in backend/docs/SCRIPT_FORMAT.md), optionally with a real photo (`photo: nasa:PIA14111`, a web address or a file).
Each object gets an object model sheet (four views, drawn from the real photo when there is one), and that sheet is sent as a reference
with every picture that shows the object, so Voyager always looks like the real Voyager and never like an invented space station."""
import re
import shutil
from pathlib import Path

import httpx

SHEET_STYLE = (
    "A clean object model sheet for an animated film, in a bright flat-painted cartoon illustration style with clean outlines, on a plain dark navy background with a few small stars. "
    "It shows ONE object drawn four times in a neat row with space between: front view, three-quarter view, side view, view from behind. Nothing else in the picture. "
    "No text, no labels, no letters, no numbers, no logos, no watermark."
)
SPACE_KINDS = {"spacecraft", "probe", "space probe", "satellite", "spaceship", "rocket"}
SPACE_WORDS = re.compile(r"\b(space|orbit|planets?|jupiter|saturn|uranus|neptune|stars?|galaxy|solar system|moon|io|titan|cosmos|interstellar|heliosphere)\b", re.I)
NASA = re.compile(r"^nasa:\s*([A-Za-z0-9_-]+)$", re.IGNORECASE)


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "object"


def sheet_path(root: Path, item: dict) -> Path:
    return root / "objects" / f"{item['id']}.jpg"


def photo_path(root: Path, item: dict) -> Path:
    return root / "objects" / f"{item['id']}_photo.jpg"


def photo_url(spec: str) -> str:
    """`nasa:PIA14111` -> the full picture in NASA's public-domain image library; a web address stays as it is."""
    match = NASA.match(spec.strip())
    return f"https://images-assets.nasa.gov/image/{match.group(1)}/{match.group(1)}~orig.jpg" if match else spec.strip()


def fetch_photo(root: Path, item: dict) -> Path | None:
    """The object's real photo, downloaded (or copied) once. None when there is none or it cannot be read as a picture."""
    target = photo_path(root, item)
    if target.is_file():
        return target
    spec = str(item.get("photo", "")).strip()
    if not spec:
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if Path(spec).is_file():
            shutil.copyfile(spec, target)
        else:
            response = httpx.get(photo_url(spec), follow_redirects=True, timeout=120)
            if response.status_code != 200:
                return None
            target.write_bytes(response.content)
        from PIL import Image
        with Image.open(target) as image:
            image.verify()
    except Exception:
        target.unlink(missing_ok=True)
        return None
    return target


def single_path(root: Path, item: dict) -> Path:
    return root / "objects" / f"{item['id']}_single.png"


def single_view(root: Path, item: dict) -> Path | None:
    """ONE view of the object, cut out of its model sheet: the picture model copies whatever it is given, so a sheet with four views would put four objects in a scene.
    The views are found as the groups of picture columns that are not background; the three-quarter view (the second) is used, else the widest. None when there is no sheet."""
    target = single_path(root, item)
    sheet = sheet_path(root, item)
    if target.is_file() and (not sheet.is_file() or target.stat().st_mtime >= sheet.stat().st_mtime):
        return target
    if not sheet.is_file():
        return None
    try:
        import numpy as np
        from PIL import Image
        with Image.open(sheet) as image:
            rgb = np.asarray(image.convert("RGB")).astype(np.int16)
        height, width, _ = rgb.shape
        corners = np.concatenate([rgb[:20, :20].reshape(-1, 3), rgb[:20, -20:].reshape(-1, 3), rgb[-20:, :20].reshape(-1, 3), rgb[-20:, -20:].reshape(-1, 3)])
        background = np.median(corners, axis=0)
        mask = np.abs(rgb - background).sum(axis=2) > 90  # stars are tiny: a column needs several object pixels
        columns = mask.sum(axis=0) > max(6, height // 60)
        groups, start = [], None
        for x, filled in enumerate(columns):
            if filled and start is None:
                start = x
            elif not filled and start is not None:
                if x - start > width // 25:
                    groups.append((start, x))
                start = None
        if start is not None and width - start > width // 25:
            groups.append((start, width))
        if not groups:
            return None
        left, right = groups[1] if len(groups) == 4 else max(groups, key=lambda g: g[1] - g[0])
        rows = np.flatnonzero(mask[:, left:right].sum(axis=1) > 2)
        top, bottom = (int(rows[0]), int(rows[-1]) + 1) if len(rows) else (0, height)
        pad = 24
        crop = Image.open(sheet).convert("RGB").crop((max(0, left - pad), max(0, top - pad), min(width, right + pad), min(height, bottom + pad)))
        target.parent.mkdir(parents=True, exist_ok=True)
        crop.save(target)
        return target
    except Exception:
        return None


def sheet_prompt(item: dict, with_photo: bool) -> str:
    source = " It is the real object shown in input image 0: keep its real shape, parts and proportions exactly." if with_photo else ""
    return f"{SHEET_STYLE} The object: {item['name']}, {item.get('kind') or 'object'}: {item.get('look', '')}.{source}"


def objects_in_picture(script: dict, beat: dict) -> list[dict]:
    """The story's objects this beat's picture shows: named in the picture text, or its kind is named (for example 'spacecraft') while the line talks about it."""
    picture = f"{beat.get('image_prompt', '')} {beat.get('picture', '')}".lower()
    line = str(beat.get("text", "")).lower()
    shown = []
    for item in script.get("objects", []):
        names = [part for part in (item["name"], *item["name"].split(), item.get("spoken_name", "")) if part and len(part) > 2]
        named = any(part.lower() in picture for part in names)
        kind = str(item.get("kind", "")).lower()
        talked = item.get("spoken_name") and item["spoken_name"].lower() in line
        only = len(script.get("objects", [])) == 1
        in_space = kind in SPACE_KINDS and only and SPACE_WORDS.search(picture)  # a picture in space may get a spacecraft drawn by the model: it must be the right one
        if named or in_space or (kind and re.search(rf"\b{re.escape(kind)}\b", picture) and (talked or only)):
            shown.append(item)
    return shown


def prompt_part(items: list[dict], with_sheets: bool) -> str:
    if not items:
        return ""
    described = "; ".join(f"{item['name']} ({item.get('kind') or 'object'}): {item.get('look', '')}" for item in items)
    keep = (" Each of them has a reference image showing that one object: draw it with exactly that shape, parts and colours, only ONCE in the picture, at the angle and size this scene needs; never invent another design and never repeat it."
            if with_sheets else "")
    return f"These objects of the story always look exactly like this: {described}.{keep}"
