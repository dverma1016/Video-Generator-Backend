"""The studio's YouTube channels and what each one means for a video.

A project remembers its channel (`channel` in state.json) from the moment it is created:
- "bink":   the Bink channel. The cartoon host Bink appears where the story needs him (this is how every video was made so far).
- "binkai": the Bink AI channel. Science videos WITHOUT the Bink character: no host in any picture, no studio-TV beats, no character in thumbnails.
Projects without a `channel` belong to "bink", so older projects open and render exactly as before.
"""
from __future__ import annotations

DEFAULT_CHANNEL = "bink"
CHANNEL_IDS = ("bink", "binkai")
_LABELS = {"bink": "Bink", "binkai": "Bink AI"}

NO_CHARACTER_RULE = (
    "\n\nIMPORTANT, THIS CHANNEL HAS NO HOST CHARACTER: ignore every mention of the cartoon guide above. In EVERY beat `bink` is exactly \"none\", "
    "`media` is always \"image\" (never \"stock\" or \"diagram\": there is no studio TV), and no picture shows a mascot or a recurring cartoon host. "
    "Pictures show only the story itself: its real places, objects, machines, nature and the people of the story when it has them."
)


def default_theme(channel: str | None, config=None) -> str:
    """The picture look a channel's videos get unless the owner picks another one: Bink = anime film, Bink AI = clay stop-motion (set in config: BINK_THEME, BINKAI_THEME)."""
    channel = normalise(channel)
    if config is not None:
        value = getattr(config, "binkai_theme" if channel == "binkai" else "bink_theme", "")
        if value:
            return value
    return "clay" if channel == "binkai" else "anime_cel"


def normalise(channel: str | None) -> str:
    channel = (channel or "").strip().lower()
    return channel if channel in CHANNEL_IDS else DEFAULT_CHANNEL


def channel_of(state: dict | None) -> str:
    return normalise((state or {}).get("channel"))


def has_character(channel_or_state: str | dict | None) -> bool:
    channel = channel_or_state if isinstance(channel_or_state, str) or channel_or_state is None else channel_of(channel_or_state)
    return normalise(channel) == "bink"


def label(channel: str | None, config=None) -> str:
    channel = normalise(channel)
    if channel == "binkai" and config is not None and getattr(config, "binkai_channel_name", ""):
        return config.binkai_channel_name
    return _LABELS[channel]


def strip_character(script: dict) -> int:
    """Remove the host from every beat of a script (a channel without a character). Returns how many beats were changed."""
    changed = 0
    for section in script.get("sections", []):
        for beat in section.get("beats", []):
            before = (beat.get("bink", "none"), beat.get("media", "image"))
            if beat.get("bink", "none") != "none":
                beat["bink"] = "none"
            if beat.get("media") in ("stock", "diagram"):
                beat["media"] = "image"
                beat["stock_query"] = ""
            changed += before != (beat.get("bink", "none"), beat.get("media", "image"))
    return changed
