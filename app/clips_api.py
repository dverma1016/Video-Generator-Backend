"""API of the Clip Shorts section (cutting Shorts from long videos). Separate from the animation studio."""
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import get_config
from .services import clipper, youtube_upload

router = APIRouter(prefix="/api/clips", tags=["clip shorts"])
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
YOUTUBE_LINK = re.compile(r"https?://(www\.|m\.)?(youtube\.com|youtu\.be)/")


class ClipRequest(BaseModel):
    title: str = Field(default="", max_length=150)
    source_type: str = "path"  # studio | path (also an uploaded file) | youtube
    source_path: str = Field(default="", max_length=1000)
    source_url: str = Field(default="", max_length=500)
    studio_kind: str = ""  # long | short
    studio_id: str = ""
    count: int = Field(default=0, ge=0, le=12)  # 0 = the CLIPS_COUNT setting
    language: str = ""  # hi | en | "" = decided from the source
    auto_approve: bool = False
    framing: str = Field(default="", pattern="^(blur|crop|)$")  # a wide video in the tall frame: blur = the whole picture over a blurred copy, crop = fill the frame by cutting the sides


class MomentEdit(BaseModel):
    id: int = 0  # 0 = a moment the user adds
    start: float
    end: float
    title: str = ""
    hook: str = ""
    label: str | None = Field(default=None, max_length=60)  # what the video is about, shown on the Short; None keeps what is saved
    keep: bool = True


class MomentList(BaseModel):
    moments: list[MomentEdit]


class RedoRequest(BaseModel):
    start: float | None = None
    end: float | None = None


def _project(clip_id: str) -> dict:
    try:
        return clipper.read_state(clip_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Clip project not found") from exc


def _idle(clip_id: str) -> dict:
    state = _project(clip_id)
    if state["status"] in clipper.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is working right now; pause it or wait until it stops")
    return state


@router.get("/options")
def options() -> dict:
    config = get_config()
    return {
        "count": config.clips_count, "min_seconds": config.clips_min_seconds, "max_seconds": config.clips_max_seconds,
        "resolution": config.clips_resolution, "background": config.clips_background,
        "ready": {"groq_key": bool(config.groq_api_key), "youtube_key": bool(config.youtube_api_key)},
    }


@router.get("/studio-videos")
def studio_videos() -> list[dict]:
    """Finished long and Short videos of this studio, ready to be cut into Shorts."""
    return clipper.studio_videos()


@router.post("/upload")
async def upload(request: Request, name: str = "video.mp4") -> dict:
    """The video file from the user's computer (the browser sends the raw file); returns the path to use when starting the project."""
    suffix = Path(name).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise HTTPException(status_code=400, detail="Choose an .mp4, .mov, .mkv, .webm, .avi or .m4v video file.")
    target = clipper.upload_dir() / f"{uuid.uuid4().hex[:12]}{suffix}"
    size = 0
    try:
        with target.open("wb") as handle:
            async for chunk in request.stream():
                size += len(chunk)
                if size > 6 * 1024 ** 3:
                    raise HTTPException(status_code=400, detail="The video is bigger than 6 GB. Cut a shorter part of it first.")
                handle.write(chunk)
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    if size == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="The file is empty")
    return {"path": str(target), "name": Path(name).stem[:100], "megabytes": round(size / 1e6)}


@router.post("/projects", status_code=202)
def create(payload: ClipRequest) -> dict:
    language_kind, source_url = "", ""
    source = Path("")
    if payload.source_type == "studio":  # the studio's own videos: yours by definition
        try:
            source = clipper.studio_path(payload.studio_kind, payload.studio_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        language_kind = payload.studio_kind
        title = payload.title.strip() or payload.studio_id
    elif payload.source_type == "youtube":
        source_url = payload.source_url.strip()
        if not YOUTUBE_LINK.match(source_url):
            raise HTTPException(status_code=400, detail="Paste a full YouTube link (https://www.youtube.com/watch?v=… or https://youtu.be/…).")
        title = payload.title.strip() or "YouTube video"
    else:
        source = Path(payload.source_path.strip().strip('"'))
        if not source.is_file() or source.suffix.lower() not in VIDEO_SUFFIXES:
            raise HTTPException(status_code=400, detail="That path is not a video file on this computer. Choose the file with the button, or paste the full path of an .mp4, .mov, .mkv or .webm file.")
        title = payload.title.strip() or source.stem[:100]
    clip_id = clipper.new_clip_id()
    clipper.clip_dir(clip_id).mkdir(parents=True)
    state = clipper.write_state(
        clip_id, id=clip_id, title=title[:100], title_set=bool(payload.title.strip()), status="queued", stage="queued", progress=0, message="Waiting to start",
        source_type=payload.source_type, source_kind="own", source_path="" if source_url else str(source), source_url=source_url, credit="",
        count=payload.count or get_config().clips_count, framing=payload.framing, language=clipper.language_for(language_kind, payload.language), auto_approve=payload.auto_approve,
        moments_approved=False, clips_approved=False, created_at=datetime.now(timezone.utc).isoformat(), clips=[], moments=[],
    )
    clipper.start(clip_id)
    return state


@router.get("/projects")
def projects() -> list[dict]:
    return clipper.list_projects()


@router.get("/projects/{clip_id}")
def project(clip_id: str) -> dict:
    return _project(clip_id)


@router.post("/projects/{clip_id}/pause", status_code=202)
def pause(clip_id: str) -> dict:
    _project(clip_id)
    return clipper.request_pause(clip_id)


@router.post("/projects/{clip_id}/resume", status_code=202)
def resume(clip_id: str) -> dict:
    state = _project(clip_id)
    if state["status"] in clipper.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is already working")
    if state["status"] not in ("paused", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail="The project is not paused")
    return clipper.resume(clip_id)


@router.post("/projects/{clip_id}/cancel", status_code=202)
def cancel(clip_id: str) -> dict:
    """Stops the project (a working one at the next safe point). Nothing made so far is deleted."""
    _project(clip_id)
    return clipper.cancel(clip_id)


@router.delete("/projects/{clip_id}", status_code=204)
def delete_project(clip_id: str) -> None:
    """Removes the project with its Shorts (a Short that was already uploaded stays on YouTube)."""
    _project(clip_id)
    try:
        clipper.delete(clip_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/projects/{clip_id}/approve", status_code=202)
def approve(clip_id: str) -> dict:
    _idle(clip_id)
    try:
        return clipper.approve(clip_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/projects/{clip_id}/moments")
def edit_moments(clip_id: str, payload: MomentList) -> dict:
    _idle(clip_id)
    try:
        return clipper.update_moments(clip_id, [item.model_dump() for item in payload.moments])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{clip_id}/clips/{moment_id}/redo", status_code=202)
def redo(clip_id: str, moment_id: int, payload: RedoRequest) -> dict:
    _idle(clip_id)
    try:
        return clipper.redo_clip(clip_id, moment_id, payload.start, payload.end)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Short not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class UploadShort(BaseModel):
    title: str = Field(max_length=100)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = []
    privacy: str | None = Field(default=None, pattern="^(private|unlisted|public)$")
    publish_at: str | None = None  # ISO time: the Short stays private until then


@router.get("/youtube-status")
def youtube_status() -> dict:
    config = get_config()
    return {"connected": youtube_upload.configured(config), "privacy": config.youtube_privacy}


@router.get("/projects/{clip_id}/clips/{moment_id}/publish")
def publish_defaults(clip_id: str, moment_id: int) -> dict:
    """The title, description and tags that would go to YouTube for this Short (the page lets the user change them)."""
    state = _project(clip_id)
    clip = next((c for c in state.get("clips", []) if c["id"] == moment_id), None)
    if not clip:
        raise HTTPException(status_code=404, detail="Short not found")
    return {**clipper.default_publish(clip, state), "uploaded": state.get("uploads", {}).get(str(moment_id))}


@router.post("/projects/{clip_id}/clips/{moment_id}/upload")
def upload_short(clip_id: str, moment_id: int, payload: UploadShort) -> dict:
    """Publishes one Short to the user's channel, only when this is called (the Upload button)."""
    _project(clip_id)
    try:
        return clipper.upload_short(clip_id, moment_id, payload.title, payload.description, payload.tags, payload.privacy, payload.publish_at)
    except youtube_upload.YouTubeNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/projects/{clip_id}/preview")
def preview(clip_id: str, start: float, end: float) -> FileResponse:
    """A small preview of a part of the source video (to check where a Short starts and ends)."""
    state = _project(clip_id)
    if state["status"] in clipper.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is working right now")
    try:
        path = clipper.preview(clip_id, start, end)
    except (FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)[:200]) from exc
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@router.get("/projects/{clip_id}/files/{name}")
def clip_file(clip_id: str, name: str) -> FileResponse:
    if not (clipper.CLIP_FILE.fullmatch(name) or clipper.THUMB_FILE.fullmatch(name)):
        raise HTTPException(status_code=404, detail="File not found")
    try:
        path = clipper.clip_dir(clip_id) / name
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="File not found") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, media_type="image/jpeg" if name.endswith(".jpg") else "video/mp4", filename=f"{clip_id}-{name}", headers={"Cache-Control": "no-cache"})
