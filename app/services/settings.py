import json

from sqlalchemy.orm import Session

from ..config import AppConfig
from ..models import Setting
from ..schemas import SettingsPayload


def settings_from_config(config: AppConfig) -> SettingsPayload:
    return SettingsPayload(
        gemini_text_model=config.gemini_text_model,
        gemini_tts_model=config.gemini_tts_model,
        voice_engine=config.voice_engine,
        openai_image_model=config.openai_image_model,
        openai_image_quality=config.openai_image_quality,
        sound_design=config.sound_design,
        ffmpeg_executable=config.ffmpeg_executable,
        ffprobe_executable=config.ffprobe_executable,
        fonts_dir=str(config.fonts_dir),
        output_root=str(config.output_root),
    )


def get_settings(db: Session, config: AppConfig) -> SettingsPayload:
    values = settings_from_config(config).model_dump()
    for row in db.query(Setting).all():
        if row.key in values:
            values[row.key] = json.loads(row.value_json)
    return SettingsPayload.model_validate(values)


def save_settings(db: Session, payload: SettingsPayload) -> SettingsPayload:
    for key, value in payload.model_dump().items():
        row = db.get(Setting, key)
        if row:
            row.value_json = json.dumps(value)
        else:
            db.add(Setting(key=key, value_json=json.dumps(value)))
    db.commit()
    return payload
