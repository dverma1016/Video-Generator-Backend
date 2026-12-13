from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR
REPOSITORY_ROOT = BACKEND_DIR.parent  # the "video generator" folder: backend/, frontend/, output/ and studio_assets/ sit side by side in it
LOCAL_OUTPUT_ROOT = REPOSITORY_ROOT / "output"  # everything the studio makes (projects, videos, caches), outside the code
# Heavy, non-code files (music, sound effects, fonts, BINK images, channel branding) live in <project>/studio_assets/, next to backend/.
# Move them anywhere with ASSETS_ROOT in backend/.env.
DEFAULT_ASSETS_ROOT = REPOSITORY_ROOT / "studio_assets"


class AppConfig(BaseSettings):
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    # Who may use the API. The browser never talks to the backend directly: the frontend's server forwards every /api call and adds this key
    # (header X-Studio-Key). When it is set, a call without the right key gets 403 and the /docs pages are off. Empty = open (local use only).
    api_access_key: str = ""
    allowed_origins: str = "http://127.0.0.1:5173,http://localhost:5173"  # comma separated: the frontend address(es) a browser may call from
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'story_studio.db').as_posix()}"
    output_root: Path = LOCAL_OUTPUT_ROOT / "short_videos"
    assets_root: Path = DEFAULT_ASSETS_ROOT  # music/, sfx/, fonts/, characters/bink, backgrounds/bink, channel_branding/
    api_account_name: str = "Account 1"
    api_account_name_2: str = "Account 2"
    api_account_name_3: str = "Account 3"
    api_account_name_4: str = "Account 4"
    api_account_name_5: str = "Account 5"
    api_account_name_6: str = "Account 6"
    api_account_name_7: str = "Account 7"
    api_account_name_8: str = "Account 8"
    api_account_name_9: str = "Account 9"
    api_account_name_10: str = "Account 10"
    api_account_name_11: str = "Account 11"
    api_account_name_12: str = "Account 12"
    api_account_name_13: str = "Account 13"
    api_account_name_14: str = "Account 14"
    api_account_name_15: str = "Account 15"
    api_account_name_16: str = "Account 16"
    api_account_name_17: str = "Account 17"
    api_account_name_18: str = "Account 18"
    api_account_name_19: str = "Account 19"
    api_account_name_20: str = "Account 20"
    gemini_api_key: str = ""
    gemini_api_key_2: str = ""  # accounts 2-20: the next one is used when a key's quota is used up
    gemini_api_key_3: str = ""
    gemini_api_key_4: str = ""
    gemini_api_key_5: str = ""
    gemini_api_key_6: str = ""
    gemini_api_key_7: str = ""
    gemini_api_key_8: str = ""
    gemini_api_key_9: str = ""
    gemini_api_key_10: str = ""
    gemini_api_key_11: str = ""
    gemini_api_key_12: str = ""
    gemini_api_key_13: str = ""
    gemini_api_key_14: str = ""
    gemini_api_key_15: str = ""
    gemini_api_key_16: str = ""
    gemini_api_key_17: str = ""
    gemini_api_key_18: str = ""
    gemini_api_key_19: str = ""
    gemini_api_key_20: str = ""
    gemini_text_model: str = "gemini-3.8-flash"
    gemini_tts_model: str = "gemini-3.8-flash-tts"
    gemini_tts_fallback_models: str = "gemini-3.1-flash-tts-preview,gemini-2.5-flash-preview-tts,gemini-3.8-flash-lite-tts"
    openai_api_key: str = ""
    youtube_api_key: str = ""  # YouTube Data API v3 key: lets the app list the most-viewed Shorts as story ideas
    groq_api_key: str = ""  # backup writer when Gemini is busy or out of quota
    groq_api_key_2: str = ""
    groq_api_key_3: str = ""
    groq_api_key_4: str = ""
    groq_api_key_5: str = ""
    groq_api_key_6: str = ""
    groq_api_key_7: str = ""
    groq_api_key_8: str = ""
    groq_api_key_9: str = ""
    groq_api_key_10: str = ""
    groq_api_key_11: str = ""
    groq_api_key_12: str = ""
    groq_api_key_13: str = ""
    groq_api_key_14: str = ""
    groq_api_key_15: str = ""
    groq_api_key_16: str = ""
    groq_api_key_17: str = ""
    groq_api_key_18: str = ""
    groq_api_key_19: str = ""
    groq_api_key_20: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    openai_image_model: str = "gpt-image-2.5-flare"
    openai_image_quality: str = "medium"
    image_mode: str = "cloudflare"  # Short videos: "cloudflare" makes the pictures itself (free, 9:16); "manual": you make them elsewhere and upload them; "api": the older OpenAI painter
    caption_model: str = "gpt-5.4-mini"  # spells the Hinglish captions (Gemini is the fallback)
    voice_engine: str = "gemini"
    character_voices_male: str = "Charon,Orus,Fenrir,Puck"
    character_voices_female: str = "Kore,Leda,Aoede,Zephyr"
    voice_speed: float = 1.0  # multiplier on every story type's own pace
    voice_detail: str = "high"  # "high": a fresh take whenever the emotion changes; "saver": merge moods to use fewer TTS calls
    sound_design: bool = True
    music_dir: Path = DEFAULT_ASSETS_ROOT / "music"  # optional: your own licensed tracks in <mood>/ folders
    ffmpeg_executable: str = "ffmpeg"
    ffprobe_executable: str = "ffprobe"
    fonts_dir: Path = Path("C:/Windows/Fonts")
    thumbnail_fonts_dir: Path = DEFAULT_ASSETS_ROOT / "fonts"  # free display fonts (Anton, Poppins, Bebas Neue; SIL Open Font Licence) for thumbnail text
    max_job_workers: int = 1

    # Clip Shorts: cutting vertical, captioned Shorts out of long videos you have the rights to (separate from the animation studio)
    clips_output_dir: Path = LOCAL_OUTPUT_ROOT / "clip_videos"
    clips_whisper_model: str = "whisper-large-v3-turbo"  # Groq speech-to-text
    clips_language: str = "en"
    clips_count: int = 5  # Shorts per video
    clips_min_seconds: int = 25
    clips_max_seconds: int = 58
    clips_resolution: str = "720x1280"
    clips_background: str = "blur"  # "blur": wide video centred over a blurred copy; "crop": fill the frame by cropping


    # Long videos (Explainer): Hindi, 16:9, one recurring character, pictures from Cloudflare Workers AI (separate from the animation studio and Clip Shorts)
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_account_id_2: str = ""
    cloudflare_api_token_2: str = ""
    cloudflare_account_id_3: str = ""
    cloudflare_api_token_3: str = ""
    cloudflare_account_id_4: str = ""
    cloudflare_api_token_4: str = ""
    cloudflare_account_id_5: str = ""
    cloudflare_api_token_5: str = ""
    cloudflare_account_id_6: str = ""
    cloudflare_api_token_6: str = ""
    cloudflare_account_id_7: str = ""
    cloudflare_api_token_7: str = ""
    cloudflare_account_id_8: str = ""
    cloudflare_api_token_8: str = ""
    cloudflare_account_id_9: str = ""
    cloudflare_api_token_9: str = ""
    cloudflare_account_id_10: str = ""
    cloudflare_api_token_10: str = ""
    cloudflare_account_id_11: str = ""
    cloudflare_api_token_11: str = ""
    cloudflare_account_id_12: str = ""
    cloudflare_api_token_12: str = ""
    cloudflare_account_id_13: str = ""
    cloudflare_api_token_13: str = ""
    cloudflare_account_id_14: str = ""
    cloudflare_api_token_14: str = ""
    cloudflare_account_id_15: str = ""
    cloudflare_api_token_15: str = ""
    cloudflare_account_id_16: str = ""
    cloudflare_api_token_16: str = ""
    cloudflare_account_id_17: str = ""
    cloudflare_api_token_17: str = ""
    cloudflare_account_id_18: str = ""
    cloudflare_api_token_18: str = ""
    cloudflare_account_id_19: str = ""
    cloudflare_api_token_19: str = ""
    cloudflare_account_id_20: str = ""
    cloudflare_api_token_20: str = ""
    cloudflare_image_model: str = "@cf/black-forest-labs/flux-2-klein-4b"
    short_second_pictures: bool = False  # True: every Short scene gets a wide and a close picture and the cuts flip between them; False: one picture per scene
    short_language: str = "Hindi"  # the language of the Short videos and their story ideas: "Hindi" (Hinglish in Devanagari) or "English"
    short_image_width: int = 768  # Short videos: vertical 9:16 pictures (IMAGE_MODE=cloudflare)
    short_image_height: int = 1344
    explainer_output_dir: Path = LOCAL_OUTPUT_ROOT / "long_videos"
    explainer_language: str = "hi"  # "hi" (Hindi, Devanagari) or "en"
    explainer_import_min_minutes: float = 5.5  # a pasted long script shorter than this is refused with a clear message (0 = no limit); a 6 minute video needs about 55 lines
    explainer_minutes: int = 6
    explainer_parallax: bool = True  # True: a still picture is seen by a gliding camera with depth (parallax). Free, runs on this computer; a project can switch it on or off itself (EXPLAINER_PARALLAX=false turns it off everywhere)
    explainer_parallax_mode: str = "auto"  # product mode: normal camera everywhere, with depth added only where analysis says it helps
    explainer_parallax_share: float = 0.25  # auto mode: approximate maximum automatic share, rounded up; explicit directions can exceed it
    explainer_parallax_strength: float = 1.0  # how strongly the parallax camera moves (0.5 = half, 1.5 = one and a half times); the layers always move as whole pieces
    explainer_resolution: str = "2560x1440"  # 16:9 2K: YouTube shows the 1440p option and streams it with much more bitrate than 1080p; "1920x1080" renders faster
    explainer_niche: str = "human history, psychology and science mysteries explained simply, with surprising facts"
    explainer_voice_engine: str = "gemini"  # "gemini": wait for the daily quota (keeps one voice); "mixed": edge-tts speaks when Gemini is out; "edge": always edge-tts
    explainer_narrator_voice: str = "Algenib"  # the narrator the animation studio uses for its best-sounding stories
    explainer_speaking_rate: float = 0.0  # 0 = keep each take exactly as the voice model spoke it (most natural). Above 0: words a second while speaking, each take nudged towards it by at most 15%
    explainer_tts_fallback: bool = False  # False: only the best voice model is used and the video waits for its daily quota; True: weaker fallback models may fill in
    explainer_tts_model: str = ""  # the voice model for long videos; empty = GEMINI_TTS_MODEL
    explainer_collage_check: bool = True  # every picture is also asked of Gemini: 'one scene, or several pictures in one?' (one extra free Gemini call per picture; the Groq checker misses framed insets)
    explainer_layered_scenes: bool = True  # Bink channel: every scene is made in 3 separate layers (background, figure, near grass/branch) and the camera moves them by depth (services/layer_studio.py, docs/LAYERS.md); the Bink AI channel is not affected
    bink_theme: str = "anime_cel"  # the picture look of the Bink channel unless a video gets its own (see services/visual_themes.py for the ids)
    binkai_theme: str = "clay"  # the picture look of the Bink AI channel
    explainer_require_theme: bool = True  # the script cannot be approved before the owner has chosen one of the 10 picture looks (False: the old default style is used)
    explainer_single_voice: bool = True  # True: ONE signature narrator reads the whole video, characters' quoted lines too (the feeling comes from the delivery note); False: every character gets a voice of their own
    explainer_voice_pace: float = 1.0  # tempo of the voice (the animation studio's stories use 1.05-1.1)
    explainer_voice_moods: bool = False  # True: every beat is performed in its own mood (more expressive, but many more voice calls and a different take for every mood). False: one calm direction for every take
    explainer_voice_chars: int = 320  # characters per voice take: short takes sound more natural and keep the same voice
    explainer_voice_emotion: bool = True  # (new projects) a calm, natural base voice, with real emotion only on the lines that need it: a whisper, dread, a sad or serious moment, a big surprise or reveal
    cloudflare_sheet_model: str = "@cf/black-forest-labs/flux-2-klein-9b"  # the character sheets (one face used in every picture): the bigger, more detailed model (about 6-7 pictures a day on the free plan); empty = CLOUDFLARE_IMAGE_MODEL
    short_resolution: str = "1080x1920"  # Shorts made on the long-video pipeline: vertical 9:16
    short_seconds: int = 60  # default length of a new Short (30 to 180 seconds)
    explainer_music: str = "calm"  # dark, horror, calm, light or epic
    supabase_url: str = ""  # Supabase project URL; with the key below, the BINK assets are fetched from Supabase Storage
    supabase_service_role_key: str = ""  # secret key (sb_secret_...), backend only
    supabase_bink_bucket: str = "bink-assets"
    explainer_character_name: str = "Bink"
    explainer_character_root: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink"
    explainer_character_manifest: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "manifest.json"
    explainer_character_image: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "reference" / "host.png"
    explainer_character_look: str = (
        "Bink: a friendly young Indian storyteller-host with warm medium-brown skin, large dark-brown eyes, thick black eyebrows, "
        "a distinctive three-shape black hair quiff, a burnt-orange rolled-sleeve overshirt, a warm cream T-shirt with one small "
        "orange diamond spark, deep navy tapered trousers, and cream sneakers with orange heel tabs"
    )
    youtube_client_id: str = ""  # Google OAuth client for uploading to your own channel (see backend/scripts/youtube_auth.py)
    youtube_client_secret: str = ""
    youtube_refresh_token: str = ""
    # Second channel "Bink AI": no Bink character, science videos. Own login; the OAuth client may be the same one as above (empty = reuse it).
    binkai_youtube_client_id: str = ""
    binkai_youtube_client_secret: str = ""
    binkai_youtube_refresh_token: str = ""
    binkai_channel_name: str = "Bink AI"
    youtube_privacy: str = "private"  # private, unlisted or public: what an upload is set to (private is safest)
    explainer_check_model: str = ""  # the Gemini model that checks the pictures (empty: the normal text model)
    explainer_check_models: str = "gemini-3.8-flash,gemini-3.5-flash,gemini-3.5-flash-lite,gemini-flash-lite-latest,gemini-3.1-flash-lite,gemini-3.6-flash"  # the picture checkers in order: each Gemini model has its own free quota; a busy one is skipped at once
    explainer_check_groq_model: str = "qwen/qwen3.8-27b"  # Groq's free vision model: checks the pictures when Gemini is busy or slow
    explainer_character_sheet: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "sheets" / "master_model.png"  # model sheet used for inspection; scenes always receive one pose reference
    explainer_character_clean: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "reference" / "host.png"  # the single canonical identity reference
    explainer_character_poses: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "poses"  # manifest-driven full-body pose references
    explainer_check_retries: int = 4  # a picture the check finds a clear mistake in is made again until it is right, at most this many new tries (5 pictures and 5 checks in all); the 5th one that is still wrong keeps the checker's red remark under it. Every new try costs Cloudflare's free daily limit
    explainer_check_use_gemini: bool = False  # False: pictures are checked by Groq only (Gemini's free quota is kept for the script and the voice); True: Gemini models check first, Groq is the backup
    explainer_picture_check: bool = True  # on: a free AI checker looks at every picture beat by beat (extra arms or legs, cut heads, broken eyes, copies, collages) and a broken one is made again; false: you look yourself and press Fix this picture
    explainer_sound_effects: bool = True  # the soft effects (whoosh on a few cuts, hits on the big reveals); false: only voice and music
    explainer_story_cast: bool = True  # the people of a story get one fixed look (a character sheet used as a reference in every picture) and a voice of their own for their quoted lines
    explainer_story_continuity: bool = True  # the story's memory for every picture: lasting states (trapped, injured, wet, night) stay until the story ends them, and each person's face follows the moment (no smiling in sad scenes)
    explainer_script_models: str = "gemini-3.6-flash,gemini-3.5-flash"  # the script is written by GEMINI_TEXT_MODEL, then by these Gemini models when it is busy (each has its own free quota)
    explainer_script_groq_backup: bool = False  # false: when every Gemini model is busy the script waits and tries again (Groq's model invents facts and writes weaker Hindi); true: Groq writes it
    explainer_script_review: bool = True  # a small model marks lines that may be wrong, invented or off the topic (it never changes the script)
    explainer_situational_sfx: bool = True  # sounds that fit the story (rain, thunder, fire, footsteps...), planned by a small model; see services/foley.py
    explainer_synth_sfx: bool = True  # true: a story sound without your own file is made by the studio itself (your files in sfx_dir always win); false: it is left out. Was false for a while and the videos lost almost all story sounds
    sfx_dir: Path = DEFAULT_ASSETS_ROOT / "sfx"  # your own sound files in <name>/ folders win over the studio's own sounds
    explainer_music_per_section: bool = True  # the music changes with the mood of each part of the story (crossfaded)
    explainer_reference_images: bool = True  # beats that explain what something looks like show a real, openly licensed drawing or diagram (Openverse) on the TV
    explainer_stock_video: bool = True  # some long-video beats show licensed stock footage
    explainer_poses_dir: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "overlays"  # transparent manifest-driven poses beside the stock-video TV
    explainer_studio_image: Path = DEFAULT_ASSETS_ROOT / "backgrounds" / "bink" / "studio.png"  # the dark studio behind the TV
    pixabay_api_key: str = ""  # free stock video for the long videos (empty: only AI pictures are used)
    coverr_api_key: str = ""
    openverse_enabled: bool = True
    wikimedia_enabled: bool = True
    stock_allowed_licenses: str = "cc0,pdm,by,pixabay,coverr"
    explainer_second_pictures: bool = False  # True: every beat gets a wide and a close picture and the cuts flip between them; False: one (bigger, 1920 px) picture per scene
    explainer_cron_secret: str = ""  # lets a scheduler start a new video through POST /api/explainer/auto-run (empty: disabled)

    @property
    def media_licenses(self) -> frozenset[str]:
        return frozenset(name.strip().lower() for name in self.stock_allowed_licenses.split(",") if name.strip())

    @property
    def stock_clips_configured(self) -> bool:
        return bool(("pixabay" in self.media_licenses and self.pixabay_api_key.strip())
                    or ("coverr" in self.media_licenses and self.coverr_api_key.strip()))

    model_config = SettingsConfigDict(
        env_file=(BACKEND_DIR / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def prepare(self) -> None:
        # Relative filesystem overrides in backend/.env are always resolved
        # from backend/, never from whichever directory launched Python.
        path_fields = (
            "output_root", "music_dir", "thumbnail_fonts_dir", "clips_output_dir", "explainer_output_dir",
            "explainer_character_root", "explainer_character_manifest", "explainer_character_image",
            "explainer_character_sheet", "explainer_character_clean", "explainer_character_poses", "sfx_dir",
            "explainer_poses_dir", "explainer_studio_image",
        )
        self.assets_root = Path(self.assets_root)
        if not self.assets_root.is_absolute():
            self.assets_root = (BACKEND_DIR / self.assets_root).resolve()
        if self.assets_root != DEFAULT_ASSETS_ROOT:  # ASSETS_ROOT moved: every asset path that was left at its default follows it
            for field in path_fields:
                value = Path(getattr(self, field))
                if value == DEFAULT_ASSETS_ROOT or DEFAULT_ASSETS_ROOT in value.parents:
                    setattr(self, field, self.assets_root / value.relative_to(DEFAULT_ASSETS_ROOT))
        for field in path_fields:
            value = Path(getattr(self, field))
            if not value.is_absolute():
                setattr(self, field, (BACKEND_DIR / value).resolve())
        (BACKEND_DIR / "data").mkdir(parents=True, exist_ok=True)
        self.output_root.resolve().mkdir(parents=True, exist_ok=True)


ENV_FILES = (BACKEND_DIR / ".env",)
_loaded: dict = {"stamp": None, "config": None}


def _env_stamp() -> tuple:
    return tuple(path.stat().st_mtime_ns if path.exists() else 0 for path in ENV_FILES)


def get_config() -> AppConfig:
    """The settings, re-read whenever .env changes, so a new API key works on the next job without restarting the server."""
    stamp = _env_stamp()
    if _loaded["config"] is None or _loaded["stamp"] != stamp:
        config = AppConfig()
        config.prepare()
        _loaded.update(stamp=stamp, config=config)
    return _loaded["config"]
