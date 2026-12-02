"""Canonical Bink host asset registry and situation-aware pose selection."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


_SPACE = re.compile(r"\s+")


def _normalise(*parts: str) -> str:
    return " " + _SPACE.sub(" ", " ".join(str(part or "").lower() for part in parts)).strip() + " "


def _matches(text: str, keywords: list[str]) -> int:
    return sum(1 for keyword in keywords if keyword.lower() in text)


def pose_score(pose: dict, action: str = "", emotion: str = "", situation: str = "") -> int:
    """Score a manifest pose; action intentionally outweighs mood and setting."""
    action_text = _normalise(action)
    emotion_text = _normalise(action, emotion)
    situation_text = _normalise(action, emotion, situation)
    semantic_score = (
        12 * _matches(action_text, pose.get("action_keywords", []))
        + 7 * _matches(emotion_text, pose.get("emotion_keywords", []))
        + 3 * _matches(situation_text, pose.get("situation_keywords", []))
    )
    # Priority breaks ties; it must never let a setting override an explicit action.
    return semantic_score * 100 + int(pose.get("priority", 0)) if semantic_score else 0


@dataclass(frozen=True)
class BinkChoice:
    name: str
    path: Path
    description: str
    score: int


class BinkAssetLibrary:
    """Loads the deployable manifest and selects the best available Bink asset."""

    def __init__(self, root: Path, manifest: Path) -> None:
        self.root = Path(root)
        self.manifest_path = Path(manifest)
        self.data = json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def _path(self, relative: str) -> Path:
        return self.root / Path(relative)

    def identity_reference(self) -> Path | None:
        path = self._path(self.data["reference"])
        return path if path.is_file() else None

    def model_sheet(self) -> Path | None:
        path = self._path(self.data["model_sheet"])
        return path if path.is_file() else None

    def select(self, action: str = "", emotion: str = "", situation: str = "", *, overlay: bool = False) -> BinkChoice | None:
        choices: list[BinkChoice] = []

        for pose in self.data.get("poses", []):
            relative = pose.get("overlay" if overlay else "file", "")
            if not relative:
                continue
            path = self._path(relative)
            if not path.is_file():
                continue
            score = pose_score(pose, action, emotion, situation)
            if score:
                choices.append(BinkChoice(pose["name"], path, pose.get("description", ""), score))

        if choices:
            return max(choices, key=lambda choice: (choice.score, choice.name))

        fallback_key = "default_overlay" if overlay else "default_pose"
        fallback = self._path(self.data[fallback_key])
        return BinkChoice("presenting", fallback, "friendly presenting pose", 0) if fallback.is_file() else None

    def missing_files(self) -> list[Path]:
        required = [self.data.get("reference", ""), self.data.get("model_sheet", ""), self.data.get("default_pose", ""), self.data.get("default_overlay", "")]
        for pose in self.data.get("poses", []):
            required.extend((pose.get("file", ""), pose.get("overlay", "")))
        return sorted({self._path(item) for item in required if item and not self._path(item).is_file()})

