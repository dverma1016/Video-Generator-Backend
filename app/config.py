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
    gemini_api_key: str = ""
    gemini_api_key_2: str = ""  # accounts 2-5: the next one is used when a key's quota is used up
    gemini_api_key_3: str = ""
    gemini_api_key_4: str = ""
    gemini_api_key_5: str = ""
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
    cloudflare_image_model: str = "@cf/black-forest-labs/flux-2-klein-4b"
    short_second_pictures: bool = False  # True: every Short scene gets a wide and a close picture and the cuts flip between them; False: one picture per scene
    short_language: str = "Hindi"  # the language of the Short videos and their story ideas: "Hindi" (Hinglish in Devanagari) or "English"
    short_image_width: int = 768  # Short videos: vertical 9:16 pictures (IMAGE_MODE=cloudflare)
    short_image_height: int = 1344
    explainer_output_dir: Path = LOCAL_OUTPUT_ROOT / "long_videos"
    explainer_language: str = "hi"  # "hi" (Hindi, Devanagari) or "en"
    explainer_minutes: int = 6
    explainer_resolution: str = "2560x1440"  # 16:9 2K: YouTube shows the 1440p option and streams it with much more bitrate than 1080p; "1920x1080" renders faster
    explainer_niche: str = "human history, psychology and science mysteries explained simply, with surprising facts"
    explainer_voice_engine: str = "gemini"  # "gemini": wait for the daily quota (keeps one voice); "mixed": edge-tts speaks when Gemini is out; "edge": always edge-tts
    explainer_narrator_voice: str = "Algenib"  # the narrator the animation studio uses for its best-sounding stories
    explainer_speaking_rate: float = 0.0  # 0 = keep each take exactly as the voice model spoke it (most natural). Above 0: words a second while speaking, each take nudged towards it by at most 15%
    explainer_tts_fallback: bool = False  # False: only the best voice model is used and the video waits for its daily quota; True: weaker fallback models may fill in
    explainer_tts_model: str = ""  # the voice model for long videos; empty = GEMINI_TTS_MODEL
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
    explainer_check_retries: int = 1  # a picture the check finds a clear mistake in is made again at most this many times, then it is flagged for you
    explainer_picture_check: bool = False  # off: you look at the pictures yourself and press Fix this picture on a wrong one (true: an AI checker looks at every picture first, which takes long on the free tier)
    explainer_sound_effects: bool = True  # the soft effects (whoosh on a few cuts, hits on the big reveals); false: only voice and music
    explainer_story_cast: bool = True  # the people of a story get one fixed look (a character sheet used as a reference in every picture) and a voice of their own for their quoted lines
    explainer_story_continuity: bool = True  # the story's memory for every picture: lasting states (trapped, injured, wet, night) stay until the story ends them, and each person's face follows the moment (no smiling in sad scenes)
    explainer_script_review: bool = True  # a small model marks lines that may be wrong, invented or off the topic (it never changes the script)
    explainer_situational_sfx: bool = True  # sounds that fit the story (rain, thunder, fire, footsteps...), planned by a small model; see services/foley.py
    explainer_synth_sfx: bool = False  # true: a story sound without your file is made by the studio itself (less natural); false: it is left out and listed as needed
    sfx_dir: Path = DEFAULT_ASSETS_ROOT / "sfx"  # your own sound files in <name>/ folders win over the studio's own sounds
    explainer_music_per_section: bool = True  # the music changes with the mood of each part of the story (crossfaded)
    explainer_reference_images: bool = True  # beats that explain what something looks like show a real, openly licensed drawing or diagram (Openverse) on the TV
    explainer_stock_video: bool = True  # some beats of a long video show a free Pixabay clip on a TV next to BINK (needs PIXABAY_API_KEY)
    explainer_poses_dir: Path = DEFAULT_ASSETS_ROOT / "characters" / "bink" / "overlays"  # transparent manifest-driven poses beside the stock-video TV
    explainer_studio_image: Path = DEFAULT_ASSETS_ROOT / "backgrounds" / "bink" / "studio.png"  # the dark studio behind the TV
    pixabay_api_key: str = ""  # free stock video for the long videos (empty: only AI pictures are used)
    explainer_captions: bool = True  # long videos get word-by-word captions (3-4 words, the spoken word in yellow) low in the picture
    explainer_second_pictures: bool = False  # True: every beat gets a wide and a close picture and the cuts flip between them; False: one (bigger, 1920 px) picture per scene
    explainer_cron_secret: str = ""  # lets a scheduler start a new video through POST /api/explainer/auto-run (empty: disabled)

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
