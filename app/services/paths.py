from datetime import datetime
from pathlib import Path

from ..config import get_config


def project_dir(project_id: str) -> Path:
    if not project_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in project_id):
        raise ValueError("Invalid project identifier")
    root = get_config().output_root.resolve()
    target = (root / project_id).resolve()
    if root != target and root not in target.parents:
        raise ValueError("Unsafe project path")
    return target


def prepare_project_dirs(project_id: str) -> Path:
    root = project_dir(project_id)
    for name in ("images", "audio", "subtitles", "renders"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def relative_artifact(path: Path) -> str:
    return path.resolve().relative_to(get_config().output_root.resolve()).as_posix()


def resolve_artifact(relative_path: str) -> Path:
    root = get_config().output_root.resolve()
    target = (root / relative_path).resolve()
    if root != target and root not in target.parents:
        raise ValueError("Unsafe artifact path")
    return target



def next_project_id(existing: list[str]) -> str:
    """Today's date plus a serial, e.g. 2026-10-22_003, so folders sort and are recognisable at a glance."""
    prefix = datetime.now().strftime("%Y-%m-%d")
    root = get_config().output_root
    taken = set(existing) | ({path.name for path in root.iterdir()} if root.is_dir() else set())
    serials = [int(name.rsplit("_", 1)[1]) for name in taken if name.startswith(prefix + "_") and name.rsplit("_", 1)[1].isdigit()]
    return f"{prefix}_{max(serials, default=0) + 1:03d}"
