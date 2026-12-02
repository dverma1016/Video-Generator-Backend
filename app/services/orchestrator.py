import json
import subprocess
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from ..config import get_config
from ..database import SessionLocal
from ..models import Artifact, Character, Job, Project, Scene
from . import editing_director, short_review, short_script_import
from .captions import Providers, build_captions
from .cloudflare_images import ImageQuotaExhausted
from .cloudflare_painter import CloudflarePainter
from .formats import get_format, style_key, style_prompt
from .openai_agent import OpenAIImageAgent
from .paths import prepare_project_dirs, project_dir
from .preflight import check_keys
from .explainer import CLOSE_SHOT, MAX_AUTO_RETRIES, pause_for
from .settings import get_settings
from .sound_design import SoundDesigner
from .story_agent import StoryAgent
from .video_editor import Shot, VideoEditor
from .youtube_meta import create_metadata, metadata_path
from .voice_agent import VoiceStudio, assemble_voice_track, assign_voices, build_blocks, is_tense, split_names

IMAGE_WORKERS = 3

MAX_OVERRUN = 1.1  # a video may run at most this much longer than the length asked for


class CancelledError(RuntimeError):
    pass


class AwaitingImages(RuntimeError):
    """Manual image mode: the story is ready and the pictures are still to be supplied."""


class AwaitingApproval(RuntimeError):
    """A review step is done and the project waits for the user's approval before going on."""

    def __init__(self, gate: str, message: str) -> None:
        super().__init__(message)
        self.gate = gate


class AwaitingQuota(RuntimeError):
    """The free daily limit for pictures is used up: the project pauses and goes on by itself after the reset."""


def now() -> datetime:
    return datetime.now(timezone.utc)


class PipelineOrchestrator:
    def __init__(self) -> None:
        self.executor = ThreadPoolExecutor(max_workers=get_config().max_job_workers, thread_name_prefix="video-pipeline")
        self.cancel_events: dict[str, threading.Event] = {}
        self.lock = threading.Lock()

    def enqueue(self, project_id: str, job_id: int) -> None:
        with self.lock:
            event = threading.Event()
            self.cancel_events[project_id] = event
        self.executor.submit(self._run, project_id, job_id, event)

    def cancel(self, project_id: str) -> bool:
        with self.lock:
            event = self.cancel_events.get(project_id)
        if event:
            event.set()
            return True
        return False

    @staticmethod
    def _check_cancel(event: threading.Event) -> None:
        if event.is_set():
            raise CancelledError("Generation was cancelled by the user")

    @staticmethod
    def _update(db, job: Job, *, stage: str, progress: int, message: str) -> None:
        job.stage = stage
        job.progress = progress
        job.log_text = (job.log_text + f"[{now().isoformat()}] {message}\n")[-30000:]
        db.commit()

    @staticmethod
    def _create_story(db, project: Project, root: Path, settings) -> None:
        recent_titles = list(db.scalars(select(Project.title).where(Project.id != project.id).order_by(Project.created_at.desc()).limit(10)))
        agent = StoryAgent(get_config().gemini_api_key, settings.gemini_text_model, get_config().groq_api_key, get_config().groq_model)
        source = root / "script_source.txt"
        if source.is_file():
            story = short_script_import.build(
                agent,
                source.read_text(encoding="utf-8"),
                genre=project.genre,
                language=project.language,
                target_duration=int(project.target_duration),
            )
        else:
            story = agent.generate(
                topic=project.topic, genre=project.genre, duration=int(project.target_duration), recent_titles=recent_titles, language=project.language
            )
        # Shorts need a visual change every few seconds. Models sometimes ignore
        # the direction and mark most beats as continuations, producing a video
        # that holds one still for half a minute. Enforce one distinct picture
        # moment per spoken beat; the optional _b image supplies a second angle.
        for beat in story.beats:
            beat.new_image = True
        project.title = story.title
        for character in story.characters:
            db.add(Character(
                project_id=project.id, character_key=character.character_id, name=character.name,
                description_json=character.model_dump_json(),
            ))
        for beat in story.beats:
            db.add(Scene(
                project_id=project.id, scene_number=beat.beat_number, narration=beat.text, visual_prompt=beat.visual_prompt,
                characters_json=json.dumps(beat.character_ids, ensure_ascii=False), environment=beat.environment,
                emotion=beat.emotion[:100], camera_direction=beat.camera_direction[:200],
            ))
        (root / "story.json").write_text(story.model_dump_json(indent=2), encoding="utf-8")
        db.add(Artifact(project_id=project.id, artifact_type="story", file_path="story.json"))
        db.commit()

    def _make_voice(self, db, job: Job, project: Project, scenes: list[Scene], story_meta: dict, root: Path, settings, cancel: threading.Event, span: tuple[int, int] = (14, 40)) -> dict:
        config = get_config()
        fmt = get_format(project.genre)
        beats = {beat["beat_number"]: beat for beat in story_meta["beats"]}
        characters = story_meta["characters"]
        studio = VoiceStudio(
            engine=settings.voice_engine, ffmpeg=settings.ffmpeg_executable, ffprobe=settings.ffprobe_executable,
            gemini_key=config.gemini_api_key, gemini_model=settings.gemini_tts_model, openai_key=config.openai_api_key,
            voices=assign_voices(
                characters, fmt.voice,
                split_names(config.character_voices_male), split_names(config.character_voices_female),
            ),
            speed=fmt.pace * config.voice_speed, fallback_models=split_names(config.gemini_tts_fallback_models),
            profiles={"narrator": "the narrator, a gripping storyteller", **{
                c["character_id"]: f"{c['name']}, a {c.get('age_group', 'adult')} {c.get('gender', 'male')} character ({c.get('personality') or 'ordinary person'})"
                for c in characters
            }},
            genders={"narrator": "male", **{c["character_id"]: c.get("gender", "male") for c in characters}},
            language="hi" if project.language == "Hindi" else "en", verify_key=config.groq_api_key,
        )
        blocks = build_blocks(split_on_mood=config.voice_detail == "high", beats=[
            {
                "beat_number": scene.scene_number, "speaker": beats.get(scene.scene_number, {}).get("speaker", "narrator"),
                "text": scene.narration, "delivery": beats.get(scene.scene_number, {}).get("delivery", "calm, warm storytelling"),
                "pause_before": beats.get(scene.scene_number, {}).get("pause_before", 0.0),
            }
            for scene in scenes
        ])
        results = []
        for index, block in enumerate(blocks):
            self._check_cancel(cancel)
            results.append(studio.synthesize(block, root / "audio"))
            self._update(db, job, stage="narration", progress=span[0] + round((span[1] - span[0]) * (index + 1) / len(blocks)),
                         message=f"Voice {index + 1}/{len(blocks)} ready ({block.speaker}, {results[-1]['duration']:.1f}s{', edge-tts backup voice' if results[-1].get('engine') != studio.engine else ''})")
        timeline = assemble_voice_track(blocks, results, root / "audio" / "voice.wav")
        # YouTube classifies vertical videos up to three minutes as Shorts. A
        # 180-second request must therefore never use the usual 10% overrun.
        limit = min(float(project.target_duration) * MAX_OVERRUN, 180.0)
        for _ in range(2):  # too long: speed the finished takes up a little (no new recording) so the video stays within its length
            if timeline["total"] <= limit or timeline["total"] / limit > 1.35:
                break
            factor = timeline["total"] / limit * 1.02
            studio.speed = min(1.3, studio.speed * factor)
            self._update(db, job, stage="narration", progress=span[1],
                         message=f"Narration is {timeline['total']:.0f}s, over the {limit:.0f}s limit: speaking {round((factor - 1) * 100)}% faster")
            results = [studio.synthesize(block, root / "audio") for block in blocks]
            timeline = assemble_voice_track(blocks, results, root / "audio" / "voice.wav")
        (root / "audio" / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False), encoding="utf-8")
        short_review.write(root, voice_parts=[  # what the voice review page lists: every take can be played and redone
            {"index": block.index, "beats": block.beats, "text": block.text, "file": Path(result["wav"]).name, "seconds": round(result["duration"], 1),
             "engine": result.get("engine", ""), "model": result.get("model", "")}
            for block, result in zip(blocks, results)
        ])
        for scene in scenes:
            span = timeline["beats"][scene.scene_number]
            scene.start_time = span["start"]
            scene.duration = span["end"] - span["start"]
            scene.audio_path = "audio/voice.wav"
            scene.generation_status = "audio_ready"
        db.commit()
        return timeline

    def _make_images(self, db, job: Job, scenes: list[Scene], characters: list[Character], story_meta: dict, root: Path, settings, cancel: threading.Event, style: str, span: tuple[int, int] = (36, 80)) -> None:
        mode = get_config().image_mode
        manual = mode == "manual"
        painter = None if manual else (CloudflarePainter(settings.ffmpeg_executable) if mode == "cloudflare" else OpenAIImageAgent(get_config().openai_api_key, settings.openai_image_model, settings.openai_image_quality))
        sheets_end = span[0] + (span[1] - span[0]) // 5
        if manual:
            self._adopt_images(root, settings.ffmpeg_executable)
        beats = {beat["beat_number"]: beat for beat in story_meta["beats"]}
        by_key = {character.character_key: character for character in characters}
        looks = {key: json.loads(character.description_json).get("appearance_en", "") for key, character in by_key.items()}
        sheets = {key: root / "images" / f"character_{key}.png" for key in by_key}

        def paint(task: tuple[str, str, Path, list[Path]]) -> str:
            label, prompt, destination, references = task
            painter.generate(prompt, destination, references=references)
            return label

        jobs: list[tuple[str, str, Path, list[Path]]] = []
        plan: list[dict] = []  # every picture this video needs, finished or not (manual mode shows it to the user)
        for key, sheet in sheets.items():
            prompt = (
                f"{style} Character design reference sheet of {by_key[key].name}: {looks[key]} "
                "Show the same character twice on a plain warm-grey background: one full-body standing view and one close-up "
                "portrait with a neutral expression. No text, no labels."
            )
            plan.append({"name": sheet.name, "kind": "character", "required": False, "label": f"Character: {by_key[key].name}", "prompt": prompt})
            if not sheet.is_file():
                jobs.append((f"character {by_key[key].name}", prompt, sheet, []))
        if not manual:
            self._run_paint_jobs(db, job, jobs, paint, cancel, progress=(span[0], sheets_end), noun="character sheet")

        scene_jobs: list[tuple[str, str, Path, list[Path]]] = []
        previous: Scene | None = None
        for scene in scenes:
            meta = beats.get(scene.scene_number, {})
            image = root / "images" / f"scene_{scene.scene_number:03d}.png"
            if meta.get("new_image", True) or previous is None:
                ids = [i for i in json.loads(scene.characters_json) if i in by_key][:3]
                cast = "; ".join(f"{by_key[i].name}: {looks[i]}" for i in ids)
                prompt = (
                    f"{style} Scene: {scene.visual_prompt} Setting: {scene.environment}. Mood: {scene.emotion}. "
                    f"Camera: {scene.camera_direction}."
                )
                if ids:
                    prompt += f" The characters must look exactly like the attached reference sheets ({cast}); same faces, clothes and colours."
                base_prompt = prompt
                prompt += " " + short_review.variant_suffix(root, scene.scene_number)  # "New picture" asks for a different angle or lighting
                plan.append({"name": image.name, "kind": "scene", "required": True, "label": f"Scene {scene.scene_number}", "prompt": prompt.strip()})
                if not image.is_file():
                    scene_jobs.append((f"scene {scene.scene_number}", prompt, image, [sheets[i] for i in ids]))
                if short_review.read(root).get("second_pictures"):  # a second, closer picture of the same moment: the scene is cut between the two
                    close = root / "images" / f"scene_{scene.scene_number:03d}_b.png"
                    close_prompt = base_prompt + " " + CLOSE_SHOT + " " + short_review.variant_suffix(root, scene.scene_number + short_review.SECOND)
                    plan.append({"name": close.name, "kind": "scene", "required": True, "label": f"Scene {scene.scene_number} (close shot)", "prompt": close_prompt.strip()})
                    if not close.is_file():
                        scene_jobs.append((f"scene {scene.scene_number} close shot", close_prompt.strip(), close, [sheets[i] for i in ids]))
                scene.image_path = image.relative_to(root).as_posix()
            else:
                scene.image_path = previous.image_path  # same picture continues; the editor punches in for the cut
            scene.generation_status = "assets_ready"
            previous = scene
        db.commit()
        (root / "image_prompts.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")  # the review page and the upload endpoint read this list
        if manual:
            self._ask_for_images(root, plan, scene_jobs)
            return
        self._run_paint_jobs(db, job, scene_jobs, paint, cancel, progress=(sheets_end, span[1]), noun="scene image")

    @staticmethod
    def _adopt_images(root: Path, ffmpeg: str) -> None:
        """Pictures made elsewhere often arrive as .jpg or .webp; the pipeline expects .png with the same name."""
        for source in sorted((root / "images").iterdir()):
            target = source.with_suffix(".png")
            if source.suffix.lower() in (".jpg", ".jpeg", ".webp") and not target.exists():
                subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(source), str(target)], check=True)

    @staticmethod
    def _ask_for_images(root: Path, plan: list[dict], missing: list) -> None:
        """Manual image mode: write every picture's prompt, then stop until the missing ones are uploaded or dropped into images/."""
        lines = [
            "# Image prompts", "",
            f"Generate each picture (vertical 9:16) with any image model, then save it under the exact file name shown, inside `{root / 'images'}`.",
            "Then press Start in the app: finished pictures are reused.", "",
        ]
        lines += [f"### {item['name']}  ({item['label']}{'' if item['required'] else ', optional reference'})\n{item['prompt']}\n" for item in plan]
        (root / "image_prompts.md").write_text("\n".join(lines), encoding="utf-8")
        (root / "image_prompts.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        if missing:
            raise AwaitingImages(f"Waiting for {len(missing)} picture(s). Upload them in the app (or put them in {root / 'images'}), then press Start.")

    def _run_paint_jobs(self, db, job: Job, jobs: list, paint, cancel: threading.Event, *, progress: tuple[int, int], noun: str) -> None:
        if not jobs:
            return
        done = 0
        quota = False
        with ThreadPoolExecutor(max_workers=IMAGE_WORKERS) as pool:
            futures = [pool.submit(paint, item) for item in jobs]
            try:
                for future in as_completed(futures):
                    self._check_cancel(cancel)
                    try:
                        label = future.result()
                    except ImageQuotaExhausted:
                        quota = True
                        continue
                    done += 1
                    self._update(db, job, stage="images", progress=progress[0] + round((progress[1] - progress[0]) * done / len(jobs)),
                                 message=f"Painted {noun} {done}/{len(jobs)} ({label})")
            except BaseException:
                for future in futures:
                    future.cancel()
                raise
        if quota:
            raise AwaitingQuota(f"Cloudflare's free daily limit for pictures is used up ({done} of {len(jobs)} {noun}s made). It goes on by itself after the reset (05:30 India time).")

    @staticmethod
    def _gate(root: Path, gate: str) -> None:
        """Stop at a review step until the user approves it (a project started with auto-approve never stops)."""
        if short_review.needs_approval(root, gate):
            short_review.write(root, gate=gate)
            raise AwaitingApproval(gate, short_review.GATES[gate][1])

    def resume_paused(self) -> list[str]:
        """Go on with projects that paused for a daily limit or a busy service, once their wait is over."""
        resumed: list[str] = []
        db = SessionLocal()
        try:
            for project in list(db.scalars(select(Project).where(Project.status == "paused"))):
                due = short_review.read(project_dir(project.id)).get("resume_after")
                if due and datetime.fromisoformat(due) > now():
                    continue
                job = Job(project_id=project.id, stage="retrying", status="queued", progress=0)
                project.status = "queued"
                project.error_message = None
                db.add(job)
                db.commit()
                db.refresh(job)
                self.enqueue(project.id, job.id)
                resumed.append(project.id)
        finally:
            db.close()
        return resumed

    def start_resume_loop(self, interval_seconds: int = 120) -> None:
        def loop() -> None:
            while True:
                try:
                    self.resume_paused()
                except Exception:  # a bad record must not stop the loop
                    pass
                threading.Event().wait(interval_seconds)

        threading.Thread(target=loop, name="short-resume", daemon=True).start()

    def _run(self, project_id: str, job_id: int, cancel: threading.Event) -> None:
        db = SessionLocal()
        project = db.get(Project, project_id)
        job = db.get(Job, job_id)
        if not project or not job:
            db.close()
            return
        root = prepare_project_dirs(project_id)
        try:
            short_review.write(root, gate=None, resume_after=None)
            settings = get_settings(db, get_config())
            job.status = "running"
            job.started_at = now()
            job.attempts += 1
            project.status = "running"
            project.error_message = None
            db.commit()

            self._check_cancel(cancel)
            check_keys(get_config())
            self._update(db, job, stage="story", progress=4, message="Writing the story (draft, then polish)")
            scenes = list(db.scalars(select(Scene).where(Scene.project_id == project_id).order_by(Scene.scene_number)))
            if not scenes:
                self._create_story(db, project, root, settings)
                scenes = list(db.scalars(select(Scene).where(Scene.project_id == project_id).order_by(Scene.scene_number)))
            story_meta = json.loads((root / "story.json").read_text(encoding="utf-8"))
            self._update(db, job, stage="story", progress=12, message=f"Story ready: {len(scenes)} beats")
            self._gate(root, "script")

            mode = get_config().image_mode
            manual = mode == "manual"
            images_first = mode in ("manual", "cloudflare")  # pictures, then voice; the older OpenAI mode paints after the voice
            fmt = get_format(project.genre)
            style = style_prompt(style_key(project.visual_style, fmt))
            if images_first:
                characters = list(db.scalars(select(Character).where(Character.project_id == project_id)))
                self._update(db, job, stage="images", progress=14, message="Making the pictures (9:16)")
                self._make_images(db, job, scenes, characters, story_meta, root, settings, cancel, style, span=(14, 40))
                self._update(db, job, stage="images", progress=40, message="All pictures ready")
                if not manual:  # in manual mode uploading the pictures is the approval
                    self._gate(root, "images")

            self._check_cancel(cancel)
            voice_span = (42, 78) if images_first else (14, 40)
            self._update(db, job, stage="narration", progress=voice_span[0], message="Recording the multi-voice narration")
            timeline = self._make_voice(db, job, project, scenes, story_meta, root, settings, cancel, span=voice_span)
            self._update(db, job, stage="narration", progress=voice_span[1], message=f"Narration is {timeline['total']:.1f}s (target about {project.target_duration:.0f}s)")
            self._gate(root, "voice")

            self._check_cancel(cancel)
            if not images_first:
                characters = list(db.scalars(select(Character).where(Character.project_id == project_id)))
                self._update(db, job, stage="images", progress=42, message="Painting cinematic scenes")
                self._make_images(db, job, scenes, characters, story_meta, root, settings, cancel, style)

            self._check_cancel(cancel)
            beats = {beat["beat_number"]: beat for beat in story_meta["beats"]}
            texts = {scene.scene_number: scene.narration for scene in scenes}
            spoken = {number: (texts[number], [word["text"] for word in timeline["beats"][number]["words"]]) for number in texts}
            romans: dict = {}
            if project.language == "Hindi":  # English captions are the spoken words themselves; only Hindi needs Roman spelling
                try:
                    self._update(db, job, stage="sound", progress=81, message="Spelling the Hinglish captions")
                    config = get_config()
                    names = tuple(character["name"] for character in story_meta["characters"])
                    romans = build_captions(
                        root, spoken, Providers(config.openai_api_key, config.caption_model, config.gemini_api_key, settings.gemini_text_model, config.groq_api_key, config.groq_model), names,
                    )
                    capital = {part.lower(): part for name in names for part in name.split() if len(part) > 2}
                    romans = {number: [capital.get(word.lower(), word) for word in words] for number, words in romans.items()}  # Ramesh, not ramesh
                except Exception as exc:  # captions then use the built-in spelling rules
                    romans = {}
                    self._update(db, job, stage="sound", progress=81, message=f"Caption spelling by the model was skipped, using the built-in rules: {exc}")
            shots: list[Shot] = []
            previous_image = None
            for scene in scenes:
                meta = beats.get(scene.scene_number, {})
                span = timeline["beats"][scene.scene_number]
                duration = max(0.4, span["end"] - span["start"])
                words = [{**word, "roman": romans[scene.scene_number][i]} if scene.scene_number in romans else word for i, word in enumerate(span["words"])]
                close = root / "images" / f"scene_{scene.scene_number:03d}_b.png"
                has_close = close.is_file() and scene.image_path != previous_image
                if has_close:  # wide picture, then the close one (then the wide one closer again for a long scene)
                    parts = 1 if duration <= 3.2 or len(words) < 4 else 2 if duration <= 9.0 else 3
                else:
                    parts = 1 if duration <= 4.8 or len(words) < 6 else 2 if duration <= 9.0 else 3
                bounds = [0] + [round(len(words) * k / parts) for k in range(1, parts)] + [len(words)]
                for part in range(parts):
                    chunk = words[bounds[part]:bounds[part + 1]]
                    start = span["start"] if part == 0 else chunk[0]["start"]
                    end = span["end"] if part == parts - 1 else words[bounds[part + 1]]["start"]
                    shots.append(Shot(
                        number=len(shots) + 1, beat=scene.scene_number, image=close if has_close and part == 1 else root / str(scene.image_path), start=start, duration=max(0.4, end - start), words=chunk,
                        punch_in=(part > 0 and not has_close) or part > 1 or scene.image_path == previous_image, impact=bool(meta.get("impact")) and part == 0,
                        new_picture=(part == 0 and scene.image_path != previous_image) or (has_close and part == 1),
                        zoom=1.35 if has_close and part > 1 else 1.0, focus_x=0.38, focus_y=0.45,
                    ))
                previous_image = scene.image_path

            director_beats = [
                {
                    "number": scene.scene_number,
                    "text": scene.narration,
                    "delivery": beats.get(scene.scene_number, {}).get("delivery", ""),
                    "impact": bool(beats.get(scene.scene_number, {}).get("impact")),
                    "section": beats.get(scene.scene_number, {}).get("section", 0),
                }
                for scene in scenes
            ]
            self._update(db, job, stage="editing", progress=80, message="Directing camera motion, transitions and visual treatment")
            edit_plan = editing_director.load_or_create(root, director_beats, timeline)
            editing_director.apply(shots, edit_plan)

            audio = root / "audio" / "voice.wav"
            if settings.sound_design:
                self._update(db, job, stage="sound", progress=82, message=f"Composing the {fmt.music} music and sound effects")
                tense_spans: list[tuple[float, float]] = []
                for shot in shots:
                    if not is_tense(beats.get(shot.beat, {}).get("delivery", "")):
                        continue
                    end = shot.start + shot.duration
                    if tense_spans and shot.start - tense_spans[-1][1] < 0.5:
                        tense_spans[-1] = (tense_spans[-1][0], end)
                    else:
                        tense_spans.append((shot.start, end))
                audio = SoundDesigner(settings.ffmpeg_executable, get_config().music_dir).mix(
                    root / "audio" / "voice.wav", root / "audio" / "mix.wav", duration=timeline["total"],
                    cuts=[shot.start for shot in shots[1:] if shot.new_picture],
                    accents=[shot.start for shot in shots if shot.impact], tense_spans=tense_spans,
                    mood=fmt.music, accent=fmt.accent, work_dir=root / "audio" / "sfx", seed=zlib.crc32(project_id.encode()),
                )

            self._check_cancel(cancel)
            self._update(db, job, stage="rendering", progress=86, message="Rendering camera moves, captions and final MP4")
            editor = VideoEditor(settings.ffmpeg_executable, settings.ffprobe_executable, Path(settings.fonts_dir))
            final, duration = editor.render(
                title=story_meta.get("hook_title") or project.title, highlight=story_meta.get("hook_highlight", ""),
                shots=shots, audio=audio, resolution=project.resolution, project_root=root,
            )

            if not metadata_path(root).is_file():
                self._update(db, job, stage="validating", progress=94, message="Writing YouTube title, description and tags")
                try:
                    create_metadata(root, settings.gemini_text_model, project.language)
                except Exception as exc:  # the video is done; metadata can be regenerated from the video page
                    self._update(db, job, stage="validating", progress=94, message=f"YouTube metadata skipped: {exc}")
            self._update(db, job, stage="validating", progress=96, message="FFprobe verified video and audio streams")
            project.actual_duration = duration
            project.status = "completed"
            db.add(Artifact(project_id=project_id, artifact_type="video", file_path=final.relative_to(root).as_posix(), metadata_json=json.dumps({"duration": duration})))
            job.status = "completed"
            job.stage = "completed"
            job.progress = 100
            job.completed_at = now()
            job.log_text += f"[{now().isoformat()}] Completed: {final}\n"
            db.commit()
        except AwaitingApproval as exc:
            project.status = "awaiting_approval"
            project.error_message = None
            job.status = "awaiting_approval"
            job.stage = f"review_{exc.gate}"
            job.progress = short_review.GATES[exc.gate][0]
            job.completed_at = now()
            job.log_text += f"[{now().isoformat()}] Waiting for your approval: {exc.gate}\n"
            db.commit()
        except AwaitingQuota as exc:
            short_review.write(root, resume_after=short_review.next_midnight_utc().isoformat())
            project.status = "paused"
            project.error_message = None
            job.status = "paused"
            job.stage = "images"
            job.error_message = str(exc)
            job.completed_at = now()
            job.log_text += f"[{now().isoformat()}] Paused: {exc}\n"
            db.commit()
        except AwaitingImages as exc:
            project.status = "awaiting_images"
            project.error_message = None
            job.status = "awaiting_images"
            job.stage = "images"
            job.progress = 15
            job.completed_at = now()
            job.log_text += f"[{now().isoformat()}] {exc}\n"
            db.commit()
        except CancelledError as exc:
            project.status = "cancelled"
            project.error_message = str(exc)
            job.status = "cancelled"
            job.error_message = str(exc)
            job.completed_at = now()
            db.commit()
        except Exception as exc:  # Pipeline boundary: a busy or limited service pauses the project, anything else stops it with the exact reason
            pause = pause_for(str(exc))
            review = short_review.read(root)
            retries = review.get("auto_retries", 0) + 1
            if pause and retries <= MAX_AUTO_RETRIES:
                reason, minutes = pause
                short_review.write(root, auto_retries=retries, resume_after=(now() + timedelta(minutes=minutes)).isoformat())
                project.status = "paused"
                project.error_message = None
                job.status = "paused"
                job.error_message = f"{reason}. Nothing is lost: it goes on by itself in about {minutes} minutes. ({str(exc)[:140]})"
                job.completed_at = now()
                job.log_text += f"[{now().isoformat()}] Paused: {exc}\n"
            else:
                project.status = "failed"
                project.error_message = str(exc)
                job.status = "failed"
                job.error_message = str(exc)
                job.completed_at = now()
                job.log_text += f"[{now().isoformat()}] ERROR: {exc}\n"
            db.commit()
        finally:
            with self.lock:
                self.cancel_events.pop(project_id, None)
            db.close()


orchestrator = PipelineOrchestrator()
