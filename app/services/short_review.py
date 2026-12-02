"""The review steps of a Short video (script -> pictures -> voice): where it stops for the user's approval, and what the review page shows.

Kept in review.json next to the project's files, so no database change is needed."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

REVIEW_FILE = "review.json"
SECOND = 1000  # the variant counter of a scene's close picture is kept under scene number + 1000
GATES = {  # how far along each review step is, and what it tells the user
    "script": (12, "The story is ready. Read it, change any scene you like, then approve it to make the pictures."),
    "images": (40, "The pictures are ready. Look at each one: make a new one, change its prompt in the story editor or upload your own, then approve to make the voice."),
    "voice": (80, "The voice is ready. Listen to each part and redo any you do not like, then approve to make the video."),
}
VARIANTS = (  # a regenerated picture is asked for with a different look, so the answer is not the same picture again
    "", "Use a different camera angle and composition, in exactly the same illustration style.",
    "Use different lighting and a different framing, in exactly the same illustration style.",
    "Show it from a very different viewpoint with a fresh composition, in exactly the same illustration style.",
)


def read(root: Path) -> dict:
    path = root / REVIEW_FILE
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {"auto": False, "approved": [], "gate": None, "variants": {}, "voice_parts": [], "warnings": [], "resume_after": None, **data}


def write(root: Path, **changes) -> dict:
    data = {**read(root), **changes}
    (root / REVIEW_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def needs_approval(root: Path, gate: str) -> bool:
    data = read(root)
    return not data["auto"] and gate not in data["approved"]


def grant(root: Path) -> str | None:
    """Approve the step the project is waiting at. Returns which step it was (None when it was not waiting)."""
    data = read(root)
    gate = data["gate"]
    if gate and gate not in data["approved"]:
        write(root, approved=[*data["approved"], gate], gate=None)
    return gate


def variant_suffix(root: Path, scene_number: int) -> str:
    return VARIANTS[read(root)["variants"].get(str(scene_number), 0) % len(VARIANTS)]


def bump_variant(root: Path, scene_number: int) -> None:
    variants = dict(read(root)["variants"])
    variants[str(scene_number)] = variants.get(str(scene_number), 0) + 1
    write(root, variants=variants)


def next_midnight_utc() -> datetime:
    return (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
