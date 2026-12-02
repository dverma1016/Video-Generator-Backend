import hmac
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from .clips_api import router as clips_router
from .services import clipper
from .explainer_api import router as explainer_router
from .config import get_config
from .database import get_db, init_db
from .models import Job, Project, Scene
from .schemas import JobRead, ProjectCreate, ProjectDetail, ProjectRead, SceneRead, SceneUpdate, SettingsPayload, ShortScriptImport, YouTubeMetadata
from .services import explainer, short_edit, short_review, short_script_import, youtube_analytics, youtube_upload
from .services.youtube_meta import load_metadata
from .services.diagnostics import run_diagnostics
from .services.orchestrator import orchestrator
from .services.paths import next_project_id, project_dir
from .services.formats import catalog, get_format
from .services.ideas import trending_ideas
from .services.trending import get_trending
from .services import bink_storage, keypool
from .services.manual_images import load_plan, save_upload
from .services.settings import get_settings, save_settings
from .services.youtube_meta import create_metadata, load_metadata


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    bink_storage.sync_bink_assets(get_config())  # BINK images + references come from Supabase Storage
    keypool.install()  # extra Gemini / Groq / Cloudflare accounts take over when one runs out of quota
    explainer.start_scheduler()  # continues paused long videos after a quota reset
    clipper.start_scheduler()  # and paused Clip Shorts projects
    orchestrator.start_resume_loop()  # the same for Short videos
    yield


_locked = bool(get_config().api_access_key)  # a locked server also hides its /docs pages
app = FastAPI(
    title="AI Story Video Studio", version="1.0.0", lifespan=lifespan,
    docs_url=None if _locked else "/docs", redoc_url=None, openapi_url=None if _locked else "/openapi.json",
)


@app.middleware("http")
async def require_access_key(request: Request, call_next):
    """With API_ACCESS_KEY set, only the studio frontend (which knows the key) can use the API. /api/health stays open for the host's health check."""
    key = get_config().api_access_key
    if key and request.method != "OPTIONS" and request.url.path.startswith("/api") and request.url.path != "/api/health":
        if not hmac.compare_digest(request.headers.get("x-studio-key", "").encode(), key.encode()):
            return Response(content='{"detail":"Forbidden"}', status_code=status.HTTP_403_FORBIDDEN, media_type="application/json")
    return await call_next(request)


# added after the key check, so it runs first: browser pre-flight calls are answered and the 403 carries the CORS headers too
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in get_config().allowed_origins.split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def detailed_project(db: Session, project_id: str) -> Project:
    project = db.scalar(
        select(Project)
        .where(Project.id == project_id)
        .options(
            selectinload(Project.characters), selectinload(Project.scenes),
            selectinload(Project.jobs), selectinload(Project.artifacts),
        )
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def ensure_not_active(project: Project) -> None:
    if project.status in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="This project already has an active generation job")

app.include_router(clips_router)
app.include_router(explainer_router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "AI Story Video Studio", "mode": "local-only"}


@app.get("/api/system/diagnostics")
def diagnostics(db: Session = Depends(get_db)) -> dict:
    values = get_settings(db, get_config())
    config = get_config().model_copy(update=values.model_dump())
    return run_diagnostics(config)


@app.get("/api/system/api-quota")
def api_quota() -> dict:
    """Daily quota overview for the four rotating Cloudflare image accounts."""
    return keypool.cloudflare_quota_status()


@app.get("/api/analytics/dashboard")
def analytics_dashboard(refresh: bool = False, channel: str = youtube_upload.DEFAULT_CHANNEL) -> dict:
    """Channel performance and learning notes for the studio home dashboard (channel: bink or binkai)."""
    if channel not in youtube_upload.CHANNELS:
        raise HTTPException(status_code=422, detail=f"Unknown channel '{channel}'")
    try:
        return youtube_analytics.dashboard(get_config(), refresh=refresh, channel=channel)
    except youtube_upload.YouTubeNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/analytics/channels")
def analytics_channels() -> list[dict]:
    """The YouTube channels this studio works for and whether each one is connected."""
    config = get_config()
    return [
        {"id": "bink", "name": "Bink", "character": True, "connected": youtube_upload.configured(config, "bink")},
        {"id": "binkai", "name": config.binkai_channel_name, "character": False, "connected": youtube_upload.configured(config, "binkai")},
    ]


@app.put("/api/analytics/videos/{video_id}/studio-metrics")
async def save_studio_metrics(video_id: str, request: Request) -> dict:
    """Metrics visible only in YouTube Studio: impressions, CTR and 30-second retention."""
    payload = await request.json()
    values: dict = {"notes": str(payload.get("notes", ""))[:500]}
    for key in ("impressions", "ctr", "retention_30s"):
        if payload.get(key) in (None, ""):
            continue
        try:
            value = float(payload[key])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"{key} must be a number") from exc
        if value < 0 or (key in ("ctr", "retention_30s") and value > 100):
            raise HTTPException(status_code=422, detail=f"{key} is outside its valid range")
        values[key] = round(value, 2)
    try:
        return youtube_analytics.save_manual(get_config(), video_id, values)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/formats")
def formats() -> dict:
    return {**catalog(), "language": get_config().short_language}


@app.get("/api/settings", response_model=SettingsPayload)
def read_settings(db: Session = Depends(get_db)) -> SettingsPayload:
    return get_settings(db, get_config())


@app.put("/api/settings", response_model=SettingsPayload)
def update_settings(payload: SettingsPayload, db: Session = Depends(get_db)) -> SettingsPayload:
    return save_settings(db, payload)


@app.post("/api/projects", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> Project:
    project = Project(
        id=next_project_id(list(db.scalars(select(Project.id)))),
        topic=payload.topic, genre=payload.genre, language=payload.language,
        target_duration=payload.target_duration, resolution=payload.resolution,
        visual_style=payload.visual_style,
        title=(payload.topic or "नई कहानी")[:200],
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    project_dir(project.id).mkdir(parents=True, exist_ok=True)
    short_review.write(project_dir(project.id), auto=payload.auto_approve, second_pictures=get_config().short_second_pictures)
    return project


@app.post("/api/projects/import", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def import_short_script(payload: ShortScriptImport, db: Session = Depends(get_db)) -> Project:
    """Create a Short from locked narration; generation later adds only production directions and assets."""
    try:
        parsed = short_script_import.parse(payload.script, target_duration=payload.target_duration)
    except short_script_import.ShortScriptFormatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    project = Project(
        id=next_project_id(list(db.scalars(select(Project.id)))),
        topic=parsed.summary,
        genre=payload.genre,
        language=payload.language,
        target_duration=payload.target_duration,
        resolution=payload.resolution,
        visual_style=payload.visual_style,
        title=parsed.title,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    root = project_dir(project.id)
    root.mkdir(parents=True, exist_ok=True)
    (root / "script_source.txt").write_text(payload.script, encoding="utf-8")
    short_review.write(root, auto=payload.auto_approve, second_pictures=get_config().short_second_pictures)
    return project


@app.get("/api/projects", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db)) -> list[Project]:
    return list(db.scalars(select(Project).order_by(desc(Project.created_at))))


@app.get("/api/projects/{project_id}", response_model=ProjectDetail)
def get_project(project_id: str, db: Session = Depends(get_db)) -> Project:
    return detailed_project(db, project_id)


def queue_project(project: Project, db: Session, stage: str = "queued") -> Job:
    ensure_not_active(project)
    job = Job(project_id=project.id, stage=stage, status="queued", progress=0)
    project.status = "queued"
    project.error_message = None
    db.add(job)
    db.commit()
    db.refresh(job)
    orchestrator.enqueue(project.id, job.id)
    return job


@app.post("/api/projects/{project_id}/generate", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def generate(project_id: str, db: Session = Depends(get_db)) -> Job:
    return queue_project(detailed_project(db, project_id), db)


@app.get("/api/projects/{project_id}/progress", response_model=JobRead)
def progress(project_id: str, db: Session = Depends(get_db)) -> Job:
    project = detailed_project(db, project_id)
    job = db.scalar(select(Job).where(Job.project_id == project.id).order_by(desc(Job.id)).limit(1))
    if not job:
        raise HTTPException(status_code=404, detail="No generation job exists for this project")
    return job


@app.post("/api/projects/{project_id}/cancel", response_model=JobRead)
def cancel(project_id: str, db: Session = Depends(get_db)) -> Job:
    project = detailed_project(db, project_id)
    job = db.scalar(select(Job).where(Job.project_id == project.id).order_by(desc(Job.id)).limit(1))
    if not job or job.status not in {"queued", "running"}:
        raise HTTPException(status_code=409, detail="Project has no active generation job")
    if not orchestrator.cancel(project_id):
        job.status = "cancelled"
        project.status = "cancelled"
        db.commit()
    return job


@app.post("/api/projects/{project_id}/retry", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def retry(project_id: str, db: Session = Depends(get_db)) -> Job:
    return queue_project(detailed_project(db, project_id), db, stage="retrying")


@app.post("/api/projects/{project_id}/edit", response_model=JobRead)
def edit_completed_short(project_id: str, db: Session = Depends(get_db)) -> Job:
    """Re-open story/visual editing after a Short has already been rendered."""
    project = detailed_project(db, project_id)
    ensure_not_active(project)
    root = project_dir(project.id)
    short_review.write(root, auto=False, approved=[], gate="script", second_pictures=get_config().short_second_pictures)
    project.status = "awaiting_approval"
    project.error_message = None
    job = Job(
        project_id=project.id, stage="review_script", status="awaiting_approval", progress=12,
        log_text=f"[{datetime.now(timezone.utc).isoformat()}] Re-opened for story and visual editing.\n",
        completed_at=datetime.now(timezone.utc),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@app.post("/api/projects/{project_id}/more-images", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def add_more_short_images(project_id: str, db: Session = Depends(get_db)) -> Job:
    """Expand a sparse Short to one wide + close picture for every spoken beat."""
    project = detailed_project(db, project_id)
    ensure_not_active(project)
    root = project_dir(project.id)
    try:
        before, after = short_edit.expand_picture_plan(root, project.scenes)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # Speech was not changed, so its approval remains valid. Stop once at the
    # new picture review; approval then goes straight through to the re-render.
    short_review.write(root, auto=False, approved=["script", "voice"], gate=None, second_pictures=True)
    db.commit()
    job = queue_project(project, db, stage="more_images")
    job.log_text = f"[{datetime.now(timezone.utc).isoformat()}] Expanded picture plan from {before} to {after} scene images.\n"
    db.commit()
    db.refresh(job)
    return job


@app.get("/api/projects/{project_id}/review")
def project_review(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Where a Short video waits for the user's approval, and the voice parts that can be played."""
    detailed_project(db, project_id)
    review = short_review.read(project_dir(project_id))
    return {key: review[key] for key in ("gate", "approved", "auto", "voice_parts", "resume_after")}


@app.post("/api/projects/{project_id}/approve", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def approve_step(project_id: str, db: Session = Depends(get_db)) -> Job:
    """Approve the step the video waits at (story, pictures or voice) and go on to the next one."""
    project = detailed_project(db, project_id)
    if project.status != "awaiting_approval":
        raise HTTPException(status_code=409, detail="The video is not waiting for an approval")
    short_review.grant(project_dir(project.id))
    return queue_project(project, db, stage="approved")


@app.post("/api/projects/{project_id}/images/{name}/regenerate", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def regenerate_picture(project_id: str, name: str, db: Session = Depends(get_db)) -> Job:
    """Make a new picture for one scene (a different angle or lighting); the video comes back to the same review step."""
    project = detailed_project(db, project_id)
    ensure_not_active(project)
    match = re.fullmatch(r"scene_(\d{3})(_b)?\.png", name)
    if not match:
        raise HTTPException(status_code=404, detail="Only scene pictures can be made again")
    root = project_dir(project.id)
    number = int(match.group(1))
    short_review.bump_variant(root, number + (short_review.SECOND if match.group(2) else 0))
    (root / "images" / name).unlink(missing_ok=True)
    return queue_project(project, db, stage=f"new_picture_{number}")


@app.post("/api/projects/{project_id}/voice/{index}/redo", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def redo_voice_part(project_id: str, index: int, db: Session = Depends(get_db)) -> Job:
    """Record one part of the voice again (the other parts are kept)."""
    project = detailed_project(db, project_id)
    ensure_not_active(project)
    root = project_dir(project.id)
    if index not in {part["index"] for part in short_review.read(root)["voice_parts"]}:
        raise HTTPException(status_code=404, detail="Voice part not found")
    for path in (root / "audio").glob(f"block_{index:03d}.*"):
        path.unlink(missing_ok=True)
    return queue_project(project, db, stage=f"redo_voice_{index}")


@app.get("/api/projects/{project_id}/voice/{index}")
def voice_part(project_id: str, index: int, db: Session = Depends(get_db)) -> FileResponse:
    detailed_project(db, project_id)
    root = project_dir(project_id)
    for part in short_review.read(root)["voice_parts"]:
        path = root / "audio" / Path(part["file"]).name
        if part["index"] == index and path.is_file():
            return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})
    raise HTTPException(status_code=404, detail="Voice part not found")


@app.put("/api/scenes/{scene_id}", response_model=SceneRead)
def update_scene(scene_id: int, payload: SceneUpdate, db: Session = Depends(get_db)) -> Scene:
    scene = db.get(Scene, scene_id)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    project = db.get(Project, scene.project_id)
    ensure_not_active(project)
    changes = payload.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(scene, key, value)
    if changes:
        short_edit.invalidate_render_cache(project_dir(scene.project_id))
    if "narration" in changes:
        scene.audio_path = None
        scene.duration = None
        scene.start_time = None
    if set(changes) & {"visual_prompt", "environment", "emotion", "camera_direction"}:
        stale = project_dir(scene.project_id) / f"images/scene_{scene.scene_number:03d}.png"
        stale.unlink(missing_ok=True)  # the pipeline repaints any beat whose image file is missing
        stale.with_name(f"scene_{scene.scene_number:03d}_b.png").unlink(missing_ok=True)
        scene.image_path = None
    scene.generation_status = "edited"
    db.commit()
    db.refresh(scene)
    return scene


@app.post("/api/scenes/{scene_id}/regenerate", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
def regenerate_scene(scene_id: int, db: Session = Depends(get_db)) -> Job:
    scene = db.get(Scene, scene_id)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found")
    project = detailed_project(db, scene.project_id)
    ensure_not_active(project)
    short_edit.invalidate_render_cache(project_dir(project.id))
    image = project_dir(project.id) / (scene.image_path or f"images/scene_{scene.scene_number:03d}.png")
    if image.is_file():
        image.unlink()
    (project_dir(project.id) / "images" / f"scene_{scene.scene_number:03d}_b.png").unlink(missing_ok=True)
    scene.image_path = None
    scene.generation_status = "pending"
    db.commit()
    return queue_project(project, db, stage=f"regenerating_scene_{scene.scene_number}")


def final_video(project_id: str, db: Session) -> Path:
    project = detailed_project(db, project_id)
    if project.status != "completed":
        raise HTTPException(status_code=409, detail="Video is not complete")
    path = project_dir(project_id) / "final.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Final video file is missing")
    return path


@app.post("/api/projects/{project_id}/upload")
def upload_short(project_id: str, privacy: str | None = None, publish_at: str | None = None, db: Session = Depends(get_db)) -> dict:
    video = final_video(project_id, db)
    meta = load_metadata(project_dir(project_id))
    if meta is None:
        raise HTTPException(status_code=409, detail="Write the YouTube details first (Generate), then upload")
    marker = project_dir(project_id) / "youtube_upload.json"
    if marker.is_file():
        return json.loads(marker.read_text(encoding="utf-8"))
    if privacy not in (None, "private", "unlisted", "public"):
        raise HTTPException(status_code=422, detail="privacy must be private, unlisted or public")
    description = (meta.description + "\n\n" + " ".join([*meta.hashtags[:5], "#Shorts"])).strip()
    try:
        result = youtube_upload.upload(get_config(), video, meta.titles[0], description, meta.tags, category="Entertainment", privacy=privacy, publish_at=publish_at, progress_key=f"legacy:{project_id}")
    except youtube_upload.YouTubeNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    marker.write_text(json.dumps(result), encoding="utf-8")
    return result


@app.get("/api/projects/{project_id}/preview")
def preview(project_id: str, db: Session = Depends(get_db)) -> FileResponse:
    return FileResponse(final_video(project_id, db), media_type="video/mp4", filename=f"{project_id}.mp4")


@app.get("/api/projects/{project_id}/download")
def download(project_id: str, db: Session = Depends(get_db)) -> FileResponse:
    return FileResponse(final_video(project_id, db), media_type="video/mp4", filename=f"story-{project_id}.mp4")


@app.get("/api/projects/{project_id}/youtube", response_model=YouTubeMetadata)
def youtube_metadata(project_id: str, db: Session = Depends(get_db)) -> YouTubeMetadata:
    detailed_project(db, project_id)
    meta = load_metadata(project_dir(project_id))
    if meta is None:
        raise HTTPException(status_code=404, detail="YouTube details have not been generated yet")
    return meta


@app.post("/api/projects/{project_id}/youtube", response_model=YouTubeMetadata)
def regenerate_youtube_metadata(project_id: str, db: Session = Depends(get_db)) -> YouTubeMetadata:
    project = detailed_project(db, project_id)
    root = project_dir(project_id)
    if not (root / "story.json").is_file():
        raise HTTPException(status_code=409, detail="The story has not been written yet")
    try:
        return create_metadata(root, get_settings(db, get_config()).gemini_text_model, project.language)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/ideas")
def ideas(genre: str, refresh: bool = False, language: str = "", db: Session = Depends(get_db)) -> list[dict]:
    fmt = get_format(genre)
    config = get_config()
    try:
        return trending_ideas(config.gemini_api_key, get_settings(db, config).gemini_text_model, fmt.key, fmt.label, fmt.description, refresh=refresh, groq_key=config.groq_api_key, groq_model=config.groq_model, language="English" if language == "English" else config.short_language)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/trending")
def trending(refresh: bool = False, offset: int = 0, limit: int = 20, db: Session = Depends(get_db)) -> dict:
    """One page of today's most-viewed story Shorts; the page asks for the next ones as it is scrolled."""
    try:
        data = get_trending(get_settings(db, get_config()).gemini_text_model, refresh=refresh)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    offset, limit = max(0, offset), max(1, min(limit, 50))
    return {"source": data["source"], "error": data.get("error", ""), "over_100m": data.get("over_100m", 0), "total": len(data["items"]), "offset": offset, "items": data["items"][offset:offset + limit]}


@app.get("/api/projects/{project_id}/images")
def project_images(project_id: str, db: Session = Depends(get_db)) -> list[dict]:
    detailed_project(db, project_id)
    return load_plan(project_dir(project_id))


@app.get("/api/projects/{project_id}/images/{name}")
def project_image_file(project_id: str, name: str, db: Session = Depends(get_db)) -> FileResponse:
    detailed_project(db, project_id)
    root = project_dir(project_id)
    if name not in {item["name"] for item in load_plan(root)} or not (root / "images" / name).is_file():
        raise HTTPException(status_code=404, detail="Picture not found")
    return FileResponse(root / "images" / name, media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.put("/api/projects/{project_id}/images/{name}")
async def upload_project_image(project_id: str, name: str, request: Request, db: Session = Depends(get_db)) -> dict:
    project = detailed_project(db, project_id)
    ensure_not_active(project)
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty")
    try:
        save_upload(project_dir(project_id), name, data, get_settings(db, get_config()).ffmpeg_executable)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="This project has no picture with that name") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"name": name, "exists": True}


@app.delete("/api/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, db: Session = Depends(get_db)) -> Response:
    project = detailed_project(db, project_id)
    ensure_not_active(project)
    # Files are intentionally retained so deleting a library record is recoverable.
    db.delete(project)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
