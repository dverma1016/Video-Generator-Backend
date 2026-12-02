"""Build transparent stock-video overlays from the canonical Bink pose references."""

from collections import deque
from pathlib import Path

from PIL import Image


import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import get_config  # noqa: E402

ASSETS = get_config().assets_root
POSES = ASSETS / "characters" / "bink" / "poses"
OVERLAYS = ASSETS / "characters" / "bink" / "overlays"


def _background_candidate(pixel: tuple[int, int, int, int]) -> bool:
    red, green, blue, _ = pixel
    # Generated pose backgrounds vary from white through warm cream and may
    # include pale-grey floor lines. Dark character outlines form a closed
    # boundary, so only edge-connected neutral/light pixels are removed.
    return min(red, green, blue) >= 90 and max(red, green, blue) >= 150 and max(red, green, blue) - min(red, green, blue) <= 110


def remove_connected_background(image: Image.Image) -> Image.Image:
    rgba = image.convert("RGBA")
    pixels = rgba.load()
    width, height = rgba.size
    seen: set[tuple[int, int]] = set()
    queue: deque[tuple[int, int]] = deque()
    for x in range(width):
        queue.extend(((x, 0), (x, height - 1)))
    for y in range(height):
        queue.extend(((0, y), (width - 1, y)))

    while queue:
        x, y = queue.popleft()
        if (x, y) in seen or not _background_candidate(pixels[x, y]):
            continue
        seen.add((x, y))
        red, green, blue, _ = pixels[x, y]
        pixels[x, y] = (red, green, blue, 0)
        if x:
            queue.append((x - 1, y))
        if x + 1 < width:
            queue.append((x + 1, y))
        if y:
            queue.append((x, y - 1))
        if y + 1 < height:
            queue.append((x, y + 1))
    return rgba


def main() -> None:
    OVERLAYS.mkdir(parents=True, exist_ok=True)
    for source in sorted(POSES.glob("*.png")):
        remove_connected_background(Image.open(source)).save(OVERLAYS / source.name)


if __name__ == "__main__":
    main()
