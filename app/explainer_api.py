"""API for the unified long-video and Shorts workflows."""
import json
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .config import get_config
from .services import cast as casting
from .services import channels, explainer, foley, picture_check, production_quality, script_import, script_review, topic_intelligence, youtube_upload
from .services.bink_assets import BinkAssetLibrary
from .services.explainer_story import flat_beats

router = APIRouter(prefix="/api/explainer", tags=["explainer"])


def _bink_assets_ready(config) -> bool:
    try:
        library = BinkAssetLibrary(Path(config.explainer_character_root), Path(config.explainer_character_manifest))
        return library.data.get("identity_version") == "2026-v2" and not library.missing_files()
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return False


class CreateRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=600)
    minutes: int = Field(default=0, ge=0, le=15)  # 0 = EXPLAINER_MINUTES
    analysis_id: str = Field(default="", max_length=32)
    format: Literal["long", "short"] = "long"  # short: a vertical Short (30-180 seconds) made through the same steps
    seconds: int = Field(default=0, ge=0, le=180)  # ignored: a Short is as long as its story needs
    channel: Literal["bink", "binkai"] = "bink"  # bink: the host Bink may appear; binkai: Bink AI, science videos with no host character at all
    allow_weak: bool = False  # the creator chose to make a topic whose score is under the minimum anyway


class TopicRequest(BaseModel):
    topic: str = Field(min_length=3, max_length=600)
    format: Literal["long", "short"] = "long"
    search: str = Field(default="", max_length=80)  # the short search phrase of a suggested idea


class BeatEdit(BaseModel):
    text: str | None = None
    image_prompt: str | None = None
    bink: str | None = None
    delivery: str | None = None
    impact: bool | None = None


def _state(project_id: str) -> dict:
    try:
        return explainer.read_state(project_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Project not found") from exc


@router.get("/options")
def options() -> dict:
    config = get_config()
    return {
        "minutes": config.explainer_minutes, "language": config.explainer_language, "resolution": config.explainer_resolution, "character": config.explainer_character_name,
        "channels": [{"id": cid, "name": channels.label(cid, config), "character": channels.has_character(cid), "connected": youtube_upload.configured(config, cid)} for cid in channels.CHANNEL_IDS],
        "parallax": config.explainer_parallax, "parallax_mode": "auto", "voice_engine": config.explainer_voice_engine, "niche": config.explainer_niche, "short_resolution": config.short_resolution,
        "ready": {
            "gemini_key": bool(config.gemini_api_key), "groq_key": bool(config.groq_api_key),
            "cloudflare": bool(config.cloudflare_account_id and config.cloudflare_api_token),
            "character_image": _bink_assets_ready(config),
        },
    }


@router.get("/topics")
def topics(refresh: bool = False, format: Literal["long", "short"] = "long") -> list[dict]:
    """Only ideas that score at least topic_intelligence.MIN_SCORE on real YouTube data for this format, best first."""
    try:
        return explainer.topics(refresh, short=format == "short")
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/topics/analyze")
def analyze_topic(payload: TopicRequest) -> dict:
    """Demand, momentum, competition, breakout videos and a source-backed commissioning brief before scripting."""
    try:
        return topic_intelligence.analyze(payload.topic, short=payload.format == "short", search=payload.search)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Topic analysis could not finish ({str(exc)[:180]}). Try again shortly.") from exc


@router.post("/projects", status_code=202)
def create(payload: CreateRequest) -> dict:
    config = get_config()
    needed = (
        ("GEMINI_API_KEY or GROQ_API_KEY", config.gemini_api_key or config.groq_api_key),
        ("CLOUDFLARE_ACCOUNT_ID", config.cloudflare_account_id), ("CLOUDFLARE_API_TOKEN", config.cloudflare_api_token),
    )
    missing = [name for name, value in needed if not value]
    if missing:
        raise HTTPException(status_code=400, detail="Missing in .env: " + ", ".join(missing))
    if not payload.analysis_id:
        raise HTTPException(status_code=409, detail="Analyze this topic first. The script should not spend the week's free quota on an unvalidated idea.")
    analysis = topic_intelligence.load(payload.analysis_id, payload.topic)
    if analysis is None:
        raise HTTPException(status_code=409, detail="The topic changed after analysis. Analyze the current text again.")
    if analysis.get("verdict") == "needs_a_better_angle" and not payload.allow_weak:
        raise HTTPException(status_code=409, detail=f"This topic scores {analysis['scores']['opportunity']}/100; at least {topic_intelligence.MIN_SCORE} is needed. Pick a better topic or angle, or choose 'Make it anyway'.")
    return explainer.create(payload.topic, payload.minutes or config.explainer_minutes, analysis_id=payload.analysis_id, short=payload.format == "short", seconds=payload.seconds, channel=payload.channel)


class ImportRequest(BaseModel):
    script: str = Field(min_length=20, max_length=80000)
    format: Literal["long", "short"] | None = None
    channel: Literal["bink", "binkai"] = "bink"


@router.post("/projects/import", status_code=202)
def create_from_script(payload: ImportRequest) -> dict:
    """A video from a script written outside the studio (its narration is kept exactly; the studio adds the pictures, voice, music and sounds)."""
    config = get_config()
    needed = (
        ("GEMINI_API_KEY or GROQ_API_KEY", config.gemini_api_key or config.groq_api_key),
        ("CLOUDFLARE_ACCOUNT_ID", config.cloudflare_account_id), ("CLOUDFLARE_API_TOKEN", config.cloudflare_api_token),
    )
    missing = [name for name, value in needed if not value]
    if missing:
        raise HTTPException(status_code=400, detail="Missing in .env: " + ", ".join(missing))
    try:
        return explainer.create_import(payload.script, format_hint=payload.format, channel=payload.channel)
    except script_import.ScriptFormatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects")
def projects() -> list[dict]:
    return explainer.list_projects()


@router.get("/projects/{project_id}")
def project(project_id: str) -> dict:
    return {**_state(project_id), "parallax": explainer.parallax_enabled(project_id), "parallax_mode": explainer.parallax_mode(project_id)}  # the parallax camera: this video's own choice, else the studio setting


@router.get("/projects/{project_id}/script")
def script(project_id: str) -> dict:
    _state(project_id)
    data = explainer.read_script(project_id)
    if data is None:
        raise HTTPException(status_code=404, detail="The script is not written yet")
    folder = explainer.project_dir(project_id) / "images"
    def version(number: int) -> int:  # changes only when the picture itself changes, so the browser can keep what it already has
        path = folder / explainer.image_name(number)
        return int(path.stat().st_mtime) if path.is_file() else 0

    second = bool(data.get("second_pictures"))
    old_lost = explainer.lost_kinds(explainer.read_state(project_id))
    flags = picture_check.results(explainer.project_dir(project_id))
    def stock(number: int) -> dict:
        info = explainer.stock_info(project_id, number)
        if info is None:
            return {"stock_ready": False, "stock_credit": "", "stock_page": ""}
        if info.get("kind") == "image":
            credit = f"{info.get('title', 'diagram')[:40]} ({info.get('license', '')})"
        elif info.get("own"):
            credit = "your own video"
        else:
            provider = {"coverr": "Coverr", "pixabay": "Pixabay"}.get(info.get("source", "pixabay"), "Stock footage")
            credit = f"{info['user']} on {provider}" if info.get("user") else provider
        return {"stock_ready": True, "stock_credit": credit, "stock_page": info.get("page", ""), "stock_kind": "image" if info.get("kind") == "image" else "video"}

    def lost(beat: dict) -> dict:  # a beat that has a picture only because the real diagram/clip search failed
        wish = beat.get("stock_lost") or ({"kind": old_lost[beat["number"]]} if beat["number"] in old_lost and beat.get("media") == "image" else None)
        return {"stock_lost": wish["kind"]} if wish else {"stock_lost": None}

    root = explainer.project_dir(project_id)
    plan = {entry["beat"]: entry for entry in (foley.read_plan(root / "audio") or {}).get("beats", [])}
    remarks, reviewed = script_review.saved_flags(root)
    hindi = get_config().explainer_language == "hi"
    speakers = (data.get("cast") or {}).get("lines", {})
    opening = script_review.opening_flags(flat_beats(data))  # the first 30 seconds must start with the payoff

    def extras(beat: dict) -> dict:  # the sounds of this line, what the script check noticed, and who speaks its quoted words
        entry = plan.get(beat["number"], {})
        return {"sound": {"bed": entry.get("bed", ""), "sfx": entry.get("sfx", [])}, "speaker": speakers.get(str(beat["number"]), ""),
                "text_flags": [*script_review.rule_flags(beat["text"], hindi), *opening.get(beat["number"], []), *remarks.get(str(beat["number"]), [])]}

    people = [{**person, "sheet_ready": casting.sheet_path(root, person).is_file(), "sheet_version": int(casting.sheet_path(root, person).stat().st_mtime) if casting.sheet_path(root, person).is_file() else 0}
              for person in (data.get("cast") or {}).get("people", [])]
    quality_path = root / production_quality.QUALITY_FILE
    quality = json.loads(quality_path.read_text(encoding="utf-8")) if quality_path.is_file() else None
    analysis_path = root / "topic_analysis.json"
    analysis = json.loads(analysis_path.read_text(encoding="utf-8")) if analysis_path.is_file() else None
    data = {**data, "cast": {"people": people, "lines": speakers}, "cast_listed": "cast" in data, "reviewed": reviewed, "quality": quality, "topic_analysis": analysis}
    return {**data, "beats": [{**beat, **lost(beat), **extras(beat), **(stock(beat["number"]) if beat.get("media") in ("stock", "diagram") else {}), "image_ready": version(beat["number"]) > 0, "image_version": version(beat["number"]), "layers": explainer.layer_view(project_id, beat["number"]), "image_flag": flags.get(explainer.image_name(beat["number"]), ""),
                               **({"image_b_flag": flags.get(explainer.image_name(beat["number"] + explainer.SECOND), ""), "image_b_ready": version(beat["number"] + explainer.SECOND) > 0, "image_b_version": version(beat["number"] + explainer.SECOND)} if second else {})}
                              for beat in flat_beats(data)]}


@router.put("/projects/{project_id}/beats/{number}")
def edit_beat(project_id: str, number: int, payload: BeatEdit) -> dict:
    state = _state(project_id)
    if state["status"] in explainer.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is working right now; wait until it pauses or finishes")
    try:
        return explainer.update_beat(project_id, number, payload.model_dump(exclude_none=True))
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc


@router.post("/projects/{project_id}/approve", status_code=202)
def approve(project_id: str, force: bool = False) -> dict:
    state = _state(project_id)
    if state["status"] in explainer.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is already working")
    if state["status"] != "awaiting_approval":
        raise HTTPException(status_code=409, detail="The project is not waiting for an approval")
    try:
        explainer.approve(project_id, force=force)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _state(project_id)


class RewindChoice(BaseModel):
    target: Literal["script", "images", "voice"]


@router.post("/projects/{project_id}/rewind")
def rewind(project_id: str, choice: RewindChoice) -> dict:
    """Return a review render or completed project to an earlier editable production step."""
    state = _idle(project_id)
    if state.get("status") not in ("awaiting_approval", "completed", "failed", "cancelled"):
        raise HTTPException(status_code=409, detail="Wait until the current work stops before going back")
    try:
        return explainer.rewind(project_id, choice.target)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class EditingDecisionUpdate(BaseModel):
    motion: Literal["hold", "pan_left", "pan_right", "drift_up", "drift_down", "push_in", "pull_out", "impact"] | None = None
    intensity: float | None = Field(default=None, ge=0, le=1)
    transition: Literal["cut", "soft_fade", "flash", "dip_black"] | None = None
    grade: Literal["cinematic", "warm", "cool", "noir", "vivid"] | None = None
    atmosphere: Literal["clean", "film_grain", "vignette", "dramatic"] | None = None


@router.get("/projects/{project_id}/editing-plan")
def get_editing_plan(project_id: str) -> dict:
    _state(project_id)
    try:
        return explainer.editing_plan(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/projects/{project_id}/editing-plan/{beat}")
def update_editing_plan(project_id: str, beat: int, payload: EditingDecisionUpdate) -> dict:
    _idle(project_id)
    try:
        return explainer.update_editing_plan(project_id, beat, payload.model_dump(exclude_none=True))
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Editing decision not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{project_id}/editing-plan/render", status_code=202)
def render_editing_plan(project_id: str) -> dict:
    _idle(project_id)
    try:
        return explainer.rerender_with_editing(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _idle(project_id: str) -> dict:
    state = _state(project_id)
    if state["status"] in explainer.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is working right now; wait until it stops or finishes")
    return state


class FixRequest(BaseModel):
    note: str = Field(default="", max_length=300)  # what is wrong with the picture, in any words (optional): the new picture is told to avoid it


@router.post("/projects/{project_id}/beats/{number}/regenerate", status_code=202)
def regenerate_picture(project_id: str, number: int, payload: FixRequest | None = None) -> dict:
    """Make a new picture for one beat (a different angle or lighting, and without what the note says is wrong). The project returns to the same review step afterwards."""
    _idle(project_id)
    try:
        explainer.regenerate_picture(project_id, number, (payload.note if payload else "").strip())
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    explainer.start(project_id)
    return _state(project_id)


@router.get("/projects/{project_id}/stock/{number}")
def stock_clip(project_id: str, number: int) -> FileResponse:
    _state(project_id)
    path = explainer.stock_file(project_id, number)
    if path is None:
        raise HTTPException(status_code=404, detail="No video clip or diagram for this beat")
    return FileResponse(path, media_type="image/jpeg" if path.suffix == ".jpg" else "video/mp4", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/projects/{project_id}/beats/{number}/stock/new", status_code=202)
def new_stock_clip(project_id: str, number: int) -> dict:
    """Another real video clip for this beat (the next best one for the same words)."""
    _idle(project_id)
    try:
        explainer.regenerate_stock(project_id, number)
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    explainer.start(project_id)
    return _state(project_id)


@router.post("/projects/{project_id}/stock/retry")
def retry_stock_all(project_id: str, number: int | None = None, words: str = "") -> dict:
    """Try the real diagram / clip search again for every beat that only has a picture because the search failed (or for one beat: ?number=)."""
    _idle(project_id)
    try:
        return explainer.retry_real(project_id, number, words)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/beats/{number}/stock/replace", status_code=202)
def replace_stock_clip(project_id: str, number: int) -> dict:
    """Use a cartoon picture instead of the video clip."""
    _idle(project_id)
    try:
        explainer.stock_to_picture(project_id, number)
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    explainer.start(project_id)
    return _state(project_id)


class ClipSearch(BaseModel):
    query: str = Field(min_length=1, max_length=60)


@router.post("/projects/{project_id}/beats/{number}/stock/find")
def find_stock_clip(project_id: str, number: int, search: ClipSearch) -> dict:
    """A real video clip for words you choose, for any beat (one search and one download, a few seconds)."""
    _idle(project_id)
    try:
        explainer.use_stock_clip(project_id, number, search.query)
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"number": number, "stock_ready": True}


@router.put("/projects/{project_id}/beats/{number}/clip")
async def upload_clip(project_id: str, number: int, request: Request) -> dict:
    """Use your own video for one beat (any video file; it plays on the studio TV)."""
    _idle(project_id)
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty")
    if len(data) > 800 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="The video is bigger than 800 MB; cut a shorter part of it first")
    try:
        explainer.upload_clip(project_id, number, data)
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"number": number, "stock_ready": True}


@router.put("/projects/{project_id}/images/{number}")
async def upload_picture(project_id: str, number: int, request: Request) -> dict:
    """Use your own picture for one beat (any picture file; it is cropped to 16:9)."""
    _idle(project_id)
    data = await request.body()
    if not data:
        raise HTTPException(status_code=400, detail="The file is empty")
    try:
        explainer.upload_picture(project_id, number, data)
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"number": number, "image_ready": True}


@router.post("/projects/{project_id}/voice/{index}/redo", status_code=202)
def redo_voice(project_id: str, index: int) -> dict:
    """Record one part of the voice again (the other parts are kept)."""
    _idle(project_id)
    try:
        explainer.redo_voice(project_id, index)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Voice part not found") from exc
    explainer.start(project_id)
    return _state(project_id)


@router.get("/projects/{project_id}/voice/{index}")
def voice_part(project_id: str, index: int) -> FileResponse:
    _state(project_id)
    try:
        return FileResponse(explainer.voice_file(project_id, index), media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Voice part not found") from exc


class ParallaxRequest(BaseModel):
    enabled: bool
    mode: str = ""  # accepted for older frontends; every enabled request is normalized to selective Auto


@router.post("/projects/{project_id}/parallax")
def set_parallax(project_id: str, payload: ParallaxRequest) -> dict:
    """Choose normal-only motion or selective depth for this video's next render."""
    _state(project_id)
    pending = (
        "Smart Auto selected; render again to apply depth only to suitable scenes"
        if payload.enabled else
        "Normal motion selected; render again to remove depth motion"
    )
    return explainer.write_state(project_id, parallax=payload.enabled, parallax_mode="auto", parallax_summary=pending)


@router.post("/projects/{project_id}/cancel", status_code=202)
def cancel(project_id: str) -> dict:
    """Stops the project (a working one at the next safe point). Nothing made so far is deleted; Continue goes on from there."""
    _state(project_id)
    return explainer.cancel(project_id)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str) -> None:
    """Removes the project and its files (the YouTube upload, if any, stays on YouTube)."""
    _state(project_id)
    try:
        explainer.delete(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/projects/{project_id}/refresh", status_code=202)
def refresh(project_id: str) -> dict:
    """Make whatever is missing after changes (a deleted picture, a changed line), then come back to the same review step or finish the video."""
    state = _idle(project_id)
    if state["status"] == "awaiting_approval" and state.get("gate", "script") == "script":
        raise HTTPException(status_code=409, detail="Approve the script first")
    explainer.start(project_id)
    return _state(project_id)


@router.post("/projects/{project_id}/resume", status_code=202)
def resume(project_id: str) -> dict:
    state = _state(project_id)
    if state["status"] in explainer.ACTIVE:
        raise HTTPException(status_code=409, detail="The project is already working")
    if state["status"] == "awaiting_approval":
        raise HTTPException(status_code=409, detail="Approve the current review step first")
    explainer.start(project_id)
    return _state(project_id)


@router.get("/queue")
def queue() -> dict:
    """The video that works right now and the order of the ones waiting for their turn."""
    return explainer.queue()


@router.post("/projects/{project_id}/run-next", status_code=202)
def run_next(project_id: str) -> dict:
    """Make this video the next one to work, right after the one working now."""
    _state(project_id)
    try:
        return explainer.run_next(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/projects/{project_id}/run-now", status_code=202)
def run_now(project_id: str) -> dict:
    """Make this video work now: the working one makes way at its next safe point and continues right after it."""
    _state(project_id)
    try:
        return explainer.run_now(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _thumbnail(path: Path, width: int) -> Path:
    """A small copy of a picture for the contact-sheet grids (kept in images/_thumbs, made again when the picture changes). The picture itself when it cannot be made."""
    width = min(1280, max(160, round(width / 80) * 80))
    thumb = path.parent / "_thumbs" / f"{path.stem}_{width}.jpg"
    try:
        if not thumb.is_file() or thumb.stat().st_mtime < path.stat().st_mtime:
            from PIL import Image
            thumb.parent.mkdir(exist_ok=True)
            with Image.open(path) as image:
                image = image.convert("RGB")
                image.thumbnail((width, width * 2))
                image.save(thumb, "JPEG", quality=82)
        return thumb
    except Exception:
        return path


@router.get("/projects/{project_id}/images/{number}")
def picture(project_id: str, number: int, w: int = 0) -> FileResponse:
    _state(project_id)
    path = explainer.project_dir(project_id) / "images" / explainer.image_name(number)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Picture not found")
    if w > 0:  # ?w=320: a small copy for the picture grid
        path = _thumbnail(path, w)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})  # the address carries ?v=<version>, so a changed picture has a new address


@router.get("/projects/{project_id}/layers/{number}/{name}")
def layer_picture(project_id: str, number: int, name: str, w: int = 0) -> Response:
    """One layer of a scene (a plate PNG such as background, figure_1, near_1; ?w= gives a smaller copy that keeps the transparency)."""
    _state(project_id)
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise HTTPException(status_code=404, detail="Unknown layer")
    path = explainer.project_dir(project_id) / "parallax" / Path(explainer.image_name(number)).stem / f"{name}.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Layer not found")
    headers = {"Cache-Control": "private, max-age=86400"}  # the address carries ?v=<version>
    if w <= 0:
        return FileResponse(path, media_type="image/png", headers=headers)
    import cv2

    picture = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if picture is None:
        raise HTTPException(status_code=404, detail="Layer not readable")
    width = min(1920, max(160, round(w / 80) * 80))
    small = cv2.resize(picture, (width, max(1, round(picture.shape[0] * width / picture.shape[1]))), interpolation=cv2.INTER_AREA)
    return Response(cv2.imencode(".png", small)[1].tobytes(), media_type="image/png", headers=headers)


@router.post("/projects/{project_id}/thumbnail-check")
async def thumbnail_check(project_id: str, request: Request) -> dict:
    """Look at a finished thumbnail (any picture file sent as the request body): size, blur, readable words, a visible event. Nothing is saved or changed."""
    _state(project_id)
    data = await request.body()
    if not data or len(data) > 8_000_000:
        raise HTTPException(status_code=400, detail="Send one picture file (up to 8 MB)")
    from .services import packaging_check

    path = explainer.project_dir(project_id) / "thumbnail_check.tmp"
    path.write_bytes(data)
    try:
        problems, shows = packaging_check.thumbnail_image_problems(path, get_config())
    finally:
        path.unlink(missing_ok=True)
    return {"ok": not problems, "problems": problems, "shows": shows}


@router.post("/projects/{project_id}/package", status_code=202)
def remake_package(project_id: str) -> dict:
    """Redo the research, publishing text and external-AI thumbnail prompts for a finished video."""
    state = _idle(project_id)
    if state["status"] != "completed":
        raise HTTPException(status_code=409, detail="The publishing kit is made once the video is finished")
    explainer.start_package(project_id)
    return _state(project_id)


@router.get("/projects/{project_id}/research")
def research_data(project_id: str) -> dict:
    _state(project_id)
    path = explainer.project_dir(project_id) / "research.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No research yet")
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/projects/{project_id}/music")
def music(project_id: str) -> dict:
    """Which music moods the video uses, how many tracks the folder has for each, and what to download from the YouTube Audio Library."""
    _state(project_id)
    return explainer.music_needs(project_id)


class SoundChoice(BaseModel):
    bed: str = ""
    sfx: list[str] = []


class SoundLevel(BaseModel):
    name: str
    level: float = Field(ge=0.3, le=2.5)


class MusicChoice(BaseModel):
    section: int = Field(ge=0)
    track: str | None = None  # "" = let the studio pick
    mood: str | None = None


class CharacterEdit(BaseModel):
    look: str | None = Field(default=None, max_length=400)
    new_sheet: bool = False


@router.put("/projects/{project_id}/beats/{number}/sounds")
def beat_sounds(project_id: str, number: int, choice: SoundChoice) -> dict:
    """The user's own sounds for one line (a background sound and up to two single sounds). Used by the next render."""
    _idle(project_id)
    try:
        explainer.set_beat_sounds(project_id, number, choice.bed, choice.sfx)
    except (FileNotFoundError, IndexError) as exc:
        raise HTTPException(status_code=404, detail="Beat not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return explainer.music_needs(project_id)


@router.put("/sfx-level")
def sfx_level(payload: SoundLevel) -> dict:
    """How loud one kind of sound is in every video (1 = as designed)."""
    try:
        return foley.set_level(Path(get_config().sfx_dir), payload.name, payload.level)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/projects/{project_id}/music")
def choose_music(project_id: str, choice: MusicChoice) -> dict:
    """Another mood or one chosen track for a part of the story. Used by the next render."""
    _idle(project_id)
    try:
        explainer.set_music(project_id, choice.section, choice.track, choice.mood)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Section not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return explainer.music_needs(project_id)


@router.get("/music-file")
def music_file(mood: str, name: str) -> FileResponse:
    """A track of the music library, to listen to it on the page."""
    path = explainer.music_folder(mood) / Path(name).name
    if not path.is_file() or path.suffix.lower() not in (".mp3", ".wav", ".m4a", ".ogg", ".flac"):
        raise HTTPException(status_code=404, detail="Track not found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


@router.post("/projects/{project_id}/cast/find", status_code=202)
def find_cast(project_id: str) -> dict:
    """List the people of the story (again) and draw their character sheets."""
    _idle(project_id)
    try:
        explainer.find_characters(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not list the characters right now ({str(exc)[:160]}). Try again in a few minutes.") from exc
    explainer.start(project_id)
    return _state(project_id)


@router.put("/projects/{project_id}/characters/{character_id}", status_code=202)
def edit_character(project_id: str, character_id: str, edit: CharacterEdit) -> dict:
    """Change a character's look or draw a new sheet. Pictures that are already made keep the old look until they are made again."""
    _idle(project_id)
    try:
        explainer.update_character(project_id, character_id, edit.look, edit.new_sheet)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Character not found") from exc
    explainer.start(project_id)
    return _state(project_id)


@router.get("/projects/{project_id}/characters/{character_id}")
def character_sheet(project_id: str, character_id: str) -> FileResponse:
    _state(project_id)
    path = explainer.project_dir(project_id) / "characters" / f"{casting.slug(character_id)}.jpg"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No character sheet yet")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post("/projects/{project_id}/script/review")
def review_script(project_id: str) -> dict:
    """Check the script again (after it was edited)."""
    _idle(project_id)
    data = explainer.read_script(project_id)
    if data is None:
        raise HTTPException(status_code=409, detail="The script is not written yet")
    try:
        flags = script_review.model_flags(explainer.project_dir(project_id), data.get("title", ""), flat_beats(data), explainer._quick_providers(get_config()), force=True)
        quality = explainer.stage_preproduction(project_id, data, force=True)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not check the script right now ({str(exc)[:160]}). Try again in a few minutes.") from exc
    return {"flags": flags, "quality": quality}


@router.get("/projects/{project_id}/qc")
def final_qc(project_id: str) -> dict:
    _state(project_id)
    path = explainer.project_dir(project_id) / production_quality.QC_FILE
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Final QC has not run yet")
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("/projects/{project_id}/sounds/plan")
def plan_sounds(project_id: str) -> dict:
    """Find (again) which sounds the story needs. Takes a few seconds."""
    _state(project_id)
    try:
        explainer.plan_sounds(project_id, force=True)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # the free text models are busy or out of quota
        raise HTTPException(status_code=502, detail=f"Could not plan the sounds right now ({str(exc)[:160]}). Try again in a few minutes.") from exc
    return explainer.music_needs(project_id)


@router.get("/projects/{project_id}/video")
def video(project_id: str, download: bool = False) -> FileResponse:
    _state(project_id)
    path = explainer.project_dir(project_id) / "final.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The video is not ready")
    return FileResponse(path, media_type="video/mp4", filename=f"{project_id}.mp4" if download else None)


@router.get("/projects/{project_id}/youtube")
def youtube(project_id: str) -> dict:
    _state(project_id)
    path = explainer.project_dir(project_id) / "metadata.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The YouTube details are not written yet")
    return json.loads(path.read_text(encoding="utf-8"))


class UploadRequest(BaseModel):
    privacy: str | None = Field(default=None, pattern="^(private|unlisted|public)$")
    publish_at: str | None = None  # ISO time, e.g. 2026-11-08T13:00:00Z (the video stays private until then)


class PublishEdit(BaseModel):
    title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = None


class RegenerateText(BaseModel):
    part: str = Field(pattern="^(titles|description|tags)$")


@router.get("/youtube-status")
def youtube_status(channel: str = "bink") -> dict:
    config = get_config()
    channel = channels.normalise(channel)
    login = youtube_upload.account(config, channel)
    return {"connected": youtube_upload.configured(config, channel), "privacy": config.youtube_privacy, "channel": channel,
            "channel_label": channels.label(channel, config), "account_name": login["name"], "login_ok": login["ok"], "login_expired": login["expired"], "login_problem": login["problem"]}


def _publish_view(project_id: str) -> dict:
    root = explainer.project_dir(project_id)
    meta_file = root / "metadata.json"
    meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
    state = explainer.read_state(project_id)
    return {**explainer.read_publish(project_id), "titles": meta.get("titles", []), "title_notes": meta.get("title_notes", []),
            "ready": meta_file.is_file(), "uploaded": state.get("youtube")}


@router.get("/projects/{project_id}/publish")
def publish_choice(project_id: str) -> dict:
    _state(project_id)
    return _publish_view(project_id)


@router.put("/projects/{project_id}/publish")
def publish_edit(project_id: str, edit: PublishEdit) -> dict:
    _state(project_id)
    explainer.save_publish(project_id, **edit.model_dump())
    return _publish_view(project_id)


@router.post("/projects/{project_id}/publish/regenerate")
def publish_regenerate(project_id: str, request: RegenerateText) -> dict:
    state = _state(project_id)
    if state.get("status") != "completed":
        raise HTTPException(status_code=409, detail="The video is not finished yet")
    try:
        explainer.regenerate_text(project_id, request.part)
    except Exception as exc:  # the free text models are busy or out of quota: say so, the old text stays
        raise HTTPException(status_code=502, detail=f"Could not write new text right now ({str(exc)[:160]}). Try again in a few minutes.") from exc
    return _publish_view(project_id)


@router.get("/upload-progress")
def upload_progress(key: str) -> dict:
    """How far a running YouTube upload is. The key is long:<project>, short:<project>/<short>, clip:<project>/<clip> or legacy:<project>."""
    if not re.fullmatch(r"(long|short|clip|legacy):[\w./-]{1,80}", key):
        raise HTTPException(status_code=422, detail="Unknown upload")
    return youtube_upload.progress(key)


@router.post("/projects/{project_id}/upload")
def upload_to_youtube(project_id: str, request: UploadRequest) -> dict:
    """Publishes only when called (the Publish button), using the saved title, description and tags."""
    state = _state(project_id)
    root = explainer.project_dir(project_id)
    video_path = root / "final.mp4"
    if state.get("status") != "completed" or not video_path.is_file():
        raise HTTPException(status_code=409, detail="The video is not finished yet")
    if state.get("youtube", {}).get("id"):
        return state["youtube"]
    choice = explainer.read_publish(project_id)
    if not choice["title"].strip():
        raise HTTPException(status_code=409, detail="Write the title first")
    try:
        result = youtube_upload.upload(
            get_config(), video_path, choice["title"], choice["description"], choice["tags"], category="Education",
            privacy=request.privacy, publish_at=request.publish_at, channel=channels.channel_of(state), progress_key=f"long:{project_id}")
    except youtube_upload.YouTubeNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    result = {**result, "channel": channels.channel_of(state)}
    explainer.write_state(project_id, youtube=result)
    return result


@router.post("/auto-run")
def auto_run(force: bool = False, x_cron_secret: str = Header(default="")) -> dict:
    """For a weekly scheduler: starts one new video from a fresh topic (EXPLAINER_CRON_SECRET must be set and sent in X-Cron-Secret)."""
    secret = get_config().explainer_cron_secret
    if not secret or x_cron_secret != secret:
        raise HTTPException(status_code=403, detail="Not allowed")
    try:
        return explainer.auto_run(force)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ---------------------------------------------------------------- vertical Shorts of a long video (trailer and parts)
class ShortCreate(BaseModel):
    kind: str = Field(pattern="^(trailer|part)$")
    section: int | None = Field(default=None, ge=0)


class ShortPublish(BaseModel):
    title: str = Field(max_length=100)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = []


class ShortUpload(BaseModel):
    privacy: str | None = Field(default=None, pattern="^(private|unlisted|public)$")
    publish_at: str | None = None


def _short(project_id: str, short_id: str) -> dict:
    from .services import vertical
    _state(project_id)
    try:
        return vertical.read_short(project_id, short_id)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Short not found") from exc


def _short_view(project_id: str, state: dict) -> dict:
    from .services import vertical
    script = explainer.read_script(project_id) or {"sections": []}
    lines = {beat["number"]: beat["text"] for beat in flat_beats(script)} if script.get("sections") else {}
    pictures = []
    for number in state.get("beats", []):
        path = vertical.image_file(project_id, state["id"], number)
        pictures.append({"number": number, "text": lines.get(number, ""), "ready": path.is_file(), "version": int(path.stat().st_mtime) if path.is_file() else 0})
    return {**state, "pictures": pictures, "has_video": (vertical.short_dir(project_id, state["id"]) / "final.mp4").is_file()}


@router.get("/projects/{project_id}/shorts")
def list_vertical_shorts(project_id: str) -> dict:
    from .services import vertical
    _state(project_id)
    root = explainer.project_dir(project_id) / "audio"
    return {"ready": (root / "timeline.json").is_file() and (root / "voice.wav").is_file(), "shorts": vertical.list_shorts(project_id)}


@router.post("/projects/{project_id}/shorts", status_code=202)
def create_vertical_short(project_id: str, payload: ShortCreate) -> dict:
    from .services import vertical
    _state(project_id)
    try:
        return _short_view(project_id, vertical.create(project_id, payload.kind, payload.section))
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="That part of the story does not exist") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/projects/{project_id}/shorts/{short_id}")
def get_vertical_short(project_id: str, short_id: str) -> dict:
    return _short_view(project_id, _short(project_id, short_id))


@router.get("/projects/{project_id}/shorts/{short_id}/images/{number}")
def vertical_picture(project_id: str, short_id: str, number: int) -> FileResponse:
    from .services import vertical
    _short(project_id, short_id)
    path = vertical.image_file(project_id, short_id, number)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No picture yet")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.get("/projects/{project_id}/shorts/{short_id}/video")
def vertical_video(project_id: str, short_id: str, download: bool = False) -> FileResponse:
    from .services import vertical
    _short(project_id, short_id)
    path = vertical.short_dir(project_id, short_id) / "final.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The Short is not ready")
    return FileResponse(path, media_type="video/mp4", filename=f"{project_id}-{short_id}.mp4" if download else None, headers={"Cache-Control": "no-cache"})


@router.post("/projects/{project_id}/shorts/{short_id}/approve", status_code=202)
def approve_vertical_short(project_id: str, short_id: str) -> dict:
    from .services import vertical
    _short(project_id, short_id)
    try:
        return _short_view(project_id, vertical.approve(project_id, short_id))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/projects/{project_id}/shorts/{short_id}/images/{number}/new", status_code=202)
def new_vertical_picture(project_id: str, short_id: str, number: int) -> dict:
    from .services import vertical
    _short(project_id, short_id)
    try:
        return _short_view(project_id, vertical.new_picture(project_id, short_id, number))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/projects/{project_id}/shorts/{short_id}/resume", status_code=202)
def resume_vertical_short(project_id: str, short_id: str) -> dict:
    from .services import vertical
    state = _short(project_id, short_id)
    if state["status"] in ("queued", "running"):
        raise HTTPException(status_code=409, detail="The Short is already working")
    vertical.write_short(project_id, short_id, resume_after=None)
    vertical.start(project_id, short_id)
    return _short_view(project_id, vertical.read_short(project_id, short_id))


@router.get("/projects/{project_id}/shorts/{short_id}/publish")
def vertical_publish(project_id: str, short_id: str) -> dict:
    from .services import vertical
    _short(project_id, short_id)
    return vertical.publish_choice(project_id, short_id)


@router.put("/projects/{project_id}/shorts/{short_id}/publish")
def edit_vertical_publish(project_id: str, short_id: str, payload: ShortPublish) -> dict:
    from .services import vertical
    _short(project_id, short_id)
    vertical.update_publish(project_id, short_id, payload.title, payload.description, payload.tags)
    return vertical.publish_choice(project_id, short_id)


@router.post("/projects/{project_id}/shorts/{short_id}/upload")
def upload_vertical_short(project_id: str, short_id: str, payload: ShortUpload) -> dict:
    """Publishes only when this is called (the Upload button)."""
    from .services import vertical
    _short(project_id, short_id)
    try:
        return vertical.upload(project_id, short_id, payload.privacy, payload.publish_at)
    except youtube_upload.YouTubeNotConnected as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# ---------------------------------------------------------------- the picture look: 10 options, the owner chooses one per video
class ThemeRequest(BaseModel):
    theme: str


@router.get("/projects/{project_id}/themes")
def themes(project_id: str) -> dict:
    _state(project_id)
    return explainer.themes_view(project_id)


@router.post("/projects/{project_id}/themes/previews", status_code=202)
def theme_previews(project_id: str) -> dict:
    """Make one sample picture in each of the 10 looks (takes a few minutes, uses 10 pictures of the free daily quota)."""
    _state(project_id)
    if not explainer.read_script(project_id):
        raise HTTPException(status_code=409, detail="The script is not written yet")
    explainer.start_theme_previews(project_id)
    return {**explainer.themes_view(project_id), "busy": True}


@router.get("/projects/{project_id}/themes/{theme}/preview")
def theme_preview(project_id: str, theme: str) -> FileResponse:
    _state(project_id)
    path = explainer.theme_previews_dir(project_id) / f"{Path(theme).name}.jpg"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Preview not made yet")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.post("/projects/{project_id}/theme")
def choose_theme(project_id: str, payload: ThemeRequest) -> dict:
    """Use this look for every picture of the video made from now on (pictures that already exist are not changed)."""
    _state(project_id)
    try:
        return explainer.set_theme(project_id, payload.theme)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
