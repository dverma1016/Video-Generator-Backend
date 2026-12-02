"""Pictures made outside the studio: the prompt list for a project, what is already uploaded, and saving an upload as the expected PNG."""
import json
import subprocess
from pathlib import Path

PLAN_FILE = "image_prompts.json"


def load_plan(root: Path) -> list[dict]:
    path = root / PLAN_FILE
    if not path.is_file():
        return []
    plan = json.loads(path.read_text(encoding="utf-8"))
    for item in plan:
        item["exists"] = (root / "images" / item["name"]).is_file()
    return plan


def save_upload(root: Path, name: str, data: bytes, ffmpeg: str) -> None:
    """Store an uploaded picture as images/<name> (PNG). Any picture format FFmpeg can read is accepted."""
    if name not in {item["name"] for item in load_plan(root)}:
        raise KeyError(name)
    folder = root / "images"
    folder.mkdir(parents=True, exist_ok=True)
    incoming = folder / f"{Path(name).stem}.upload"
    incoming.write_bytes(data)
    try:
        result = subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-i", str(incoming), "-frames:v", "1", "-f", "image2", "-c:v", "png", str(folder / name)],
            capture_output=True, text=True, timeout=120, check=False,
        )
    finally:
        incoming.unlink(missing_ok=True)
    if result.returncode != 0:
        raise ValueError(f"That file is not a readable picture: {result.stderr[-200:]}")
