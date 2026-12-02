import json
from pathlib import Path

from ..config import get_config
from ..schemas import YouTubeMetadata
from .llm import Providers, ask_json
from .story_agent import metadata_prompt, metadata_request, parse_metadata


def metadata_path(root: Path) -> Path:
    return root / "metadata.json"


def load_metadata(root: Path) -> YouTubeMetadata | None:
    path = metadata_path(root)
    if not path.is_file():
        return None
    return YouTubeMetadata.model_validate_json(path.read_text(encoding="utf-8"))


def render_text(meta: YouTubeMetadata) -> str:
    """Plain-text version of the metadata for pasting by hand with YouTube Studio checklist."""
    titles = "\n".join(f"{index}. {title}" for index, title in enumerate(meta.titles, start=1))
    return (
        f"==================================================\n"
        f"📋 YOUTUBE STUDIO UPLOAD GUIDE (OPTIMIZED FOR VIRALITY & MONETIZATION)\n"
        f"==================================================\n\n"
        f"1. TITLE (Mobile-optimized, under 50 chars):\n{titles}\n\n"
        f"2. DESCRIPTION (Copy-paste):\n{meta.description}\n\n"
        f"3. HASHTAGS:\n{' '.join(meta.hashtags)}\n\n"
        f"4. TAGS (Paste into Video Details -> Tags box):\n{', '.join(meta.tags)}\n\n"
        f"5. PINNED COMMENT (Pin this immediately after upload to drive comments):\n{meta.pinned_comment}\n\n"
        f"6. THUMBNAIL OVERLAY TEXT:\n{meta.thumbnail_text}\n\n"
        f"--------------------------------------------------\n"
        f"⚙️ CRITICAL YOUTUBE STUDIO SETTINGS:\n"
        f"✓ Altered / Synthetic Content: Select 'YES' (Mandatory for AI/animated content, protects channel from penalties)\n"
        f"✓ Audience: Select 'No, it's not made for kids' (keeps comments and Shorts feed recommendation active)\n"
        f"✓ Category: Select 'Entertainment' or 'Film & Animation'\n"
        f"✓ Upload Timing: Set visibility to 'Unlisted' or 'Schedule' for 1-2 hours before public release so YouTube processes high-resolution VP9/AV01 video and auto-captions.\n"
        f"==================================================\n"
    )


def create_metadata(root: Path, gemini_model: str, language: str = "English") -> YouTubeMetadata:
    """Write metadata.json and youtube.txt next to the video, from the project's story.json."""
    story = json.loads((root / "story.json").read_text(encoding="utf-8"))
    config = get_config()
    providers = Providers(config.openai_api_key, config.caption_model, config.gemini_api_key, gemini_model, config.groq_api_key, config.groq_model)
    meta = parse_metadata(ask_json(providers, metadata_prompt(language), metadata_request(story), YouTubeMetadata.model_json_schema()))
    metadata_path(root).write_text(meta.model_dump_json(indent=2), encoding="utf-8")
    (root / "youtube.txt").write_text(render_text(meta), encoding="utf-8")
    return meta
