from pathlib import Path

from app.config import get_config
from app.services.bink_assets import BinkAssetLibrary


def library() -> BinkAssetLibrary:
    config = get_config()
    return BinkAssetLibrary(Path(config.explainer_character_root), Path(config.explainer_character_manifest))


def test_the_canonical_bink_library_is_complete():
    assets = library()
    assert assets.data["identity_version"] == "2026-v2"
    assert assets.identity_reference().is_file()
    assert assets.model_sheet().is_file()
    assert assets.missing_files() == []


def test_explicit_action_beats_mood_and_setting():
    assets = library()
    assert assets.select("points at a planet", "amazed", "floating in outer space").name == "presenting"
    assert assets.select("runs toward the door", "sad", "after a tragic loss").name == "running"


def test_emotion_and_situation_choose_the_right_pose():
    assets = library()
    assert assets.select("reacts to the result", "shocked and amazed", "a sudden reveal").name == "surprised"
    assert assets.select("looks down", "sad and somber", "after a loss").name == "sad"
    assert assets.select("drifts beside the satellite", "full of wonder", "zero gravity").name == "floating"


def test_stock_video_uses_the_matching_transparent_overlay():
    assets = library()
    choice = assets.select("listens to the recording", "focused", "a quiet voice", overlay=True)
    assert choice.name == "listening" and choice.path.is_file()
