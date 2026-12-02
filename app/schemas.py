from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .services.formats import AUTO, DEFAULT_FORMAT, FORMATS, VISUAL_STYLES




class CharacterBible(BaseModel):
    character_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    name: str
    gender: Literal["male", "female"] = "male"
    age_group: Literal["child", "young", "adult", "elderly"] = "adult"
    appearance_en: str
    personality: str = ""


class Beat(BaseModel):
    """One spoken line plus the single illustration shown while it is spoken (about 3-5 seconds)."""

    beat_number: int = Field(ge=1, le=80)
    speaker: str = "narrator"
    text: str = Field(min_length=2)
    delivery: str = "calm, warm storytelling"
    pause_before: float = Field(default=0.0, ge=0.0, le=1.5)
    visual_prompt: str
    character_ids: list[str] = []
    environment: str = ""
    emotion: str = ""
    camera_direction: str = ""
    new_image: bool = True
    impact: bool = False


class StoryPackage(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    hook_title: str = ""
    hook_highlight: str = ""
    summary: str
    moral: str = ""
    characters: list[CharacterBible] = Field(min_length=1, max_length=6)
    beats: list[Beat] = Field(min_length=4, max_length=80)

    @field_validator("beats")
    @classmethod
    def beats_in_order(cls, value: list[Beat]) -> list[Beat]:
        ordered = sorted(value, key=lambda beat: beat.beat_number)
        if len({beat.beat_number for beat in ordered}) != len(ordered):
            raise ValueError("beat numbers must be unique")
        ordered[0].new_image = True
        return ordered


class CaptionBeat(BaseModel):
    beat_number: int
    words: list[str]


class CaptionBatch(BaseModel):
    beats: list[CaptionBeat]


class YouTubeMetadata(BaseModel):
    """Everything to paste into YouTube Studio for a Short."""

    titles: list[str] = Field(min_length=1, max_length=5)
    description: str
    hashtags: list[str] = []
    tags: list[str] = []
    pinned_comment: str = ""
    thumbnail_text: str = ""


class ProjectCreate(BaseModel):
    topic: str | None = Field(default=None, max_length=6000)  # an idea, instructions, or a whole script
    genre: str = DEFAULT_FORMAT  # the story type key (see /api/formats)
    language: Literal["English", "Hindi"] = "Hindi"
    target_duration: int = Field(default=90, ge=10, le=180)
    resolution: Literal["720x1280", "1080x1920"] = "1080x1920"
    visual_style: str = AUTO  # a style key, or "auto" for the story type's default look

    @field_validator("genre")
    @classmethod
    def known_story_type(cls, value: str) -> str:
        if value not in FORMATS:
            raise ValueError(f"unknown story type '{value}'")
        return value

    @field_validator("visual_style")
    @classmethod
    def known_visual_style(cls, value: str) -> str:
        if value != AUTO and value not in VISUAL_STYLES:
            raise ValueError(f"unknown visual style '{value}'")
        return value
    auto_approve: bool = False  # True: do not stop for approval after the story, the pictures and the voice


class ShortScriptImport(BaseModel):
    """A creator-written Short whose spoken lines must stay unchanged."""

    script: str = Field(min_length=20, max_length=12000)
    genre: str = DEFAULT_FORMAT
    language: Literal["English", "Hindi"] = "Hindi"
    target_duration: int = Field(default=60, ge=10, le=180)
    resolution: Literal["720x1280", "1080x1920"] = "1080x1920"
    visual_style: str = AUTO
    auto_approve: bool = False

    @field_validator("genre")
    @classmethod
    def known_story_type(cls, value: str) -> str:
        if value not in FORMATS:
            raise ValueError(f"unknown story type '{value}'")
        return value

    @field_validator("visual_style")
    @classmethod
    def known_visual_style(cls, value: str) -> str:
        if value != AUTO and value not in VISUAL_STYLES:
            raise ValueError(f"unknown visual style '{value}'")
        return value


class SceneUpdate(BaseModel):
    narration: str | None = Field(default=None, min_length=1)
    visual_prompt: str | None = Field(default=None, min_length=1)
    environment: str | None = None
    emotion: str | None = None
    camera_direction: str | None = None


class CharacterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    character_key: str
    name: str
    description_json: str
    reference_image_path: str | None
    approved: bool


class SceneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    scene_number: int
    narration: str
    visual_prompt: str
    characters_json: str
    environment: str
    emotion: str
    camera_direction: str
    image_path: str | None
    audio_path: str | None
    start_time: float | None
    duration: float | None
    generation_status: str


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    stage: str
    status: str
    progress: int
    attempts: int
    error_message: str | None
    log_text: str
    started_at: datetime | None
    completed_at: datetime | None


class ArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    artifact_type: str
    file_path: str
    metadata_json: str
    created_at: datetime


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    topic: str | None
    genre: str
    language: str
    target_duration: float
    actual_duration: float | None
    resolution: str
    visual_style: str
    status: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class ProjectDetail(ProjectRead):
    characters: list[CharacterRead] = []
    scenes: list[SceneRead] = []
    jobs: list[JobRead] = []
    artifacts: list[ArtifactRead] = []


class SettingsPayload(BaseModel):
    gemini_text_model: str
    gemini_tts_model: str
    voice_engine: Literal["gemini", "edge"]
    openai_image_model: str
    openai_image_quality: Literal["low", "medium", "high"]
    sound_design: bool
    ffmpeg_executable: str
    ffprobe_executable: str
    fonts_dir: str
    output_root: str
