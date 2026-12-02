import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .hinglish import caption_word

YELLOW = r"{\c&H004EC1E8&}"
ORANGE = r"{\c&H00007AFF&}"
WHITE = r"{\c&H00FFFFFF&}"
POP = r"{\fscx112\fscy112}"
NORMAL_SCALE = r"{\fscx100\fscy100}"
WORDS_PER_CAPTION = 3
WORDS_PER_CAPTION_WIDE = 4  # a 16:9 line is wide enough for four words
FPS = 30

# Still images should feel like deliberately framed shots, not a slideshow with a
# Ken Burns preset on every picture. Holds are intentional; pans use a restrained
# constant-scale reframe, while story-directed push/pull shots use a subtle eased
# depth move only when the beat calls for it.
MOTIONS = ["pan_right", "hold", "drift_up", "pan_left", "push_in", "drift_down", "pull_out"]

RENDER_SCALE = 2

# A still is never blown up past this many output pixels per picture pixel; beyond it the
# picture looks soft. A close look (zoom) and a push-in are reduced to stay inside it.
MAX_UPSCALE = 1.75
RENDER_VERSION = "q3"  # part of every shot's file name: bump it when the look of a rendered shot changes, so old shots are rendered again


def _picture_size(path: Path) -> tuple[int, int] | None:
    try:
        from PIL import Image

        with Image.open(path) as picture:
            return picture.size
    except Exception:  # an unreadable picture keeps the requested framing; FFmpeg reports the real problem
        return None


def _overscan(kind: str, intensity: float) -> float:
    """The extra size a camera move needs around the frame: only as much as the move travels, nothing for a still frame."""
    strength = max(0.15, min(1.0, intensity))
    if kind in ("pan_right", "pan_left"):
        return 1.004 + 2 * (0.016 + 0.032 * strength)
    if kind in ("drift_up", "drift_down"):
        return 1.004 + 2 * (0.009 + 0.018 * strength)
    if kind == "impact":
        return 1.02
    return 1.0  # hold, push_in and pull_out never show past the picture's edge


@dataclass
class Shot:
    """One beat on screen: an image, the time it is shown, and the spoken words (global clock) for captions."""

    number: int
    image: Path
    start: float
    duration: float
    words: list[dict] = field(default_factory=list)
    punch_in: bool = False
    impact: bool = False
    new_picture: bool = True
    beat: int = 0
    zoom: float = 1.0  # 1 = the whole picture; above 1 the shot is a closer crop of the same picture (a second cut without a new picture)
    focus_x: float = 0.5  # where the closer crop looks: 0 = left edge, 1 = right edge
    focus_y: float = 0.5
    video: Path | None = None  # a stock video clip instead of a still picture
    video_start: float = 0.0  # where in the clip this shot starts (seconds)
    video_crop: str = ""  # 'w:h:x:y' that removes black bars baked into a stock clip
    pose: Path | None = None  # with a stock clip: show it on a TV in BINK's studio, with this transparent BINK picture watching and explaining it
    studio: Path | None = None  # the studio background picture
    callout: str = ""  # a short label (the key fact) shown on the screen for this shot
    motion: str = ""  # explicit direction from the post-production editing plan
    motion_intensity: float = 0.45
    transition: str = "cut"
    grade: str = "cinematic"
    atmosphere: str = "clean"
    emphasis: str = "keyword"
    render_key: str = "base"  # changes when an edit decision changes, so only affected shots are rendered again


def _run(command: list[str], label: str, timeout: int = 900) -> None:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        lines = [line.strip() for line in (result.stderr or result.stdout or "").splitlines() if line.strip()]
        reason = next((line for line in reversed(lines) if "error" in line.lower() or "invalid" in line.lower()), "")
        if not reason:  # only progress lines: ffmpeg was stopped from outside (backend restarted, computer slept)
            raise RuntimeError(f"{label} stopped midway. Press Continue to try again.")
        raise RuntimeError(f"{label} failed: {reason[:150]}. Press Continue to try again.")


def _ass_time(seconds: float) -> str:
    centiseconds = max(0, round(seconds * 100))
    hours, remainder = divmod(centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    whole_seconds, fraction = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{whole_seconds:02d}.{fraction:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _motion_expressions(kind: str, frames: int, width: int, height: int, intensity: float = 0.45) -> tuple[str, str]:

    """Return smooth crop x/y expressions for a constant-scale camera move.

    FFmpeg's zoompan rounds the crop at source resolution and its linear presets
    visibly step on still images.  These expressions run on a 2x canvas, move only
    a few percent of the frame, and ease into/out of the move with a cosine curve.
    """

    last = max(1, frames - 1)

    progress = f"(0.5-0.5*cos(PI*min(n/{last},1)))"

    centre_x = "(in_w-out_w)/2"

    centre_y = "(in_h-out_h)/2"

    strength = max(0.15, min(1.0, intensity))

    x_travel = max(2, round(width * RENDER_SCALE * (0.016 + 0.032 * strength)))

    y_travel = max(2, round(height * RENDER_SCALE * (0.009 + 0.018 * strength)))

    if kind == "pan_right":

        return f"{centre_x}+{x_travel}*(2*{progress}-1)", centre_y

    if kind == "pan_left":

        return f"{centre_x}-{x_travel}*(2*{progress}-1)", centre_y

    if kind == "drift_up":

        return centre_x, f"{centre_y}-{y_travel}*(2*{progress}-1)"

    if kind == "drift_down":

        return centre_x, f"{centre_y}+{y_travel}*(2*{progress}-1)"

    if kind == "impact":

        # A brief damped, sub-frame-safe shake; scale remains constant.

        shake_frames = min(12, max(6, frames // 3))

        shake_x = f"if(lt(n,{shake_frames}),sin(n*2.35)*{max(2, round(width * 0.009))}*(1-n/{shake_frames}),0)"

        shake_y = f"if(lt(n,{shake_frames}),cos(n*2.85)*{max(2, round(height * 0.005))}*(1-n/{shake_frames}),0)"

        return f"{centre_x}+{shake_x}", f"{centre_y}+{shake_y}"

    return centre_x, centre_y


def _look_filters(shot: Shot, frames: int) -> str:
    """Consistent cinematic finishing that remains subtle enough for animation artwork."""
    grades = {
        "cinematic": "eq=contrast=1.055:saturation=1.06:brightness=-0.008",
        "warm": "eq=contrast=1.045:saturation=1.08:brightness=0.004,colorbalance=rs=.025:bs=-.018",
        "cool": "eq=contrast=1.05:saturation=.94:brightness=-0.012,colorbalance=rs=-.018:bs=.025",
        "noir": "eq=contrast=1.12:saturation=.62:brightness=-0.025",
        "vivid": "eq=contrast=1.09:saturation=1.16:brightness=-0.005",
    }
    filters = [grades.get(shot.grade, grades["cinematic"]), "unsharp=5:5:0.32:5:5:0"]
    if shot.atmosphere in ("film_grain", "dramatic"):
        filters.append("noise=alls=2:allf=t")
    if shot.atmosphere in ("vignette", "dramatic"):
        filters.append("vignette=PI/5")
    duration = frames / FPS
    if shot.transition == "flash":
        filters.append(f"fade=t=in:st=0:d={min(.14, duration / 3):.3f}:color=white")
    elif shot.transition == "dip_black":
        filters.append(f"fade=t=in:st=0:d={min(.28, duration / 3):.3f}:color=black")
    elif shot.transition == "soft_fade":
        filters.append(f"fade=t=in:st=0:d={min(.18, duration / 3):.3f}:color=black")
    return ",".join(filters)


class VideoEditor:
    def __init__(self, ffmpeg: str, ffprobe: str, fonts_dir: Path) -> None:
        self.ffmpeg = shutil.which(ffmpeg) or ffmpeg
        self.ffprobe = shutil.which(ffprobe) or ffprobe
        self.fonts_dir = fonts_dir

    def require_tools(self) -> None:
        if not shutil.which(self.ffmpeg) and not Path(self.ffmpeg).is_file():
            raise RuntimeError(f"FFmpeg executable not found: {self.ffmpeg}")
        if not shutil.which(self.ffprobe) and not Path(self.ffprobe).is_file():
            raise RuntimeError(f"FFprobe executable not found: {self.ffprobe}")
        if not self.fonts_dir.is_dir():
            raise RuntimeError(f"Fonts folder not found: {self.fonts_dir}")

    def _valid_shot(self, path: Path, frames: int, width: int, height: int) -> bool:
        """True only when a cached/rendered shot is a complete video of the expected shape.

        FFmpeg can finish and close a valid MP4, then receive a console interrupt
        while exiting. In that case its return code is non-zero even though the
        requested output is complete. Probe the artifact instead of throwing away
        good work merely because of that late exit status.
        """
        if not path.is_file() or path.stat().st_size < 1024:
            return False
        try:
            result = subprocess.run(
                [
                    self.ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames",
                    "-show_entries", "stream=codec_type,width,height,nb_read_frames", "-of", "json", str(path),
                ],
                capture_output=True, text=True, timeout=60, check=False,
            )
            if result.returncode != 0:
                return False
            streams = json.loads(result.stdout).get("streams", [])
            if len(streams) != 1:
                return False
            stream = streams[0]
            return (
                stream.get("codec_type") == "video"
                and int(stream.get("width", 0)) == width
                and int(stream.get("height", 0)) == height
                and int(stream.get("nb_read_frames", 0)) == frames
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError, subprocess.SubprocessError):
            return False

    def _render_or_reuse_shot(self, shot: Shot, index: int, width: int, height: int, clip: Path, frames: int) -> None:
        """Reuse a verified shot, otherwise render atomically and verify it."""
        if self._valid_shot(clip, frames, width, height):
            return
        temporary = clip.with_name(f"{clip.stem}.part.mp4")
        temporary.unlink(missing_ok=True)
        render_error: RuntimeError | None = None
        try:
            self._render_shot(shot, index, width, height, temporary, frames)
        except RuntimeError as exc:
            render_error = exc
        if self._valid_shot(temporary, frames, width, height):
            temporary.replace(clip)
            return
        temporary.unlink(missing_ok=True)
        if render_error is not None:
            raise render_error
        raise RuntimeError(f"Rendering shot {shot.number} produced an incomplete video ({frames} frames expected)")

    @staticmethod
    def _title_text(title: str, highlight: str) -> str:
        words = title.split()
        wanted = {part.strip(".,!?").lower() for part in highlight.split() if part.strip(".,!?")}
        marked = [
            f"{YELLOW}{_ass_escape(word)}{WHITE}" if word.strip(".,!?").lower() in wanted else _ass_escape(word)
            for word in words
        ]
        if len(words) < 3:
            return " ".join(marked)
        half, running, split = sum(len(word) for word in words) / 2, 0, 1
        for index, word in enumerate(words[:-1], start=1):
            running += len(word) + 1
            split = index
            if running >= half:
                break
        return " ".join(marked[:split]) + r"\N" + " ".join(marked[split:])

    def write_subtitles(self, title: str, highlight: str, shots: list[Shot], destination: Path, width: int, height: int) -> None:
        wide = width > height  # a 16:9 video: captions low and centred, above the player controls, no title card
        font_size = round(height * 0.056) if wide else 46 if width <= 720 else 70
        title_size = 54 if width <= 720 else 80
        outline = max(3, round(height * 0.0042)) if wide else 4 if width <= 720 else 6
        per_caption = WORDS_PER_CAPTION_WIDE if wide else WORDS_PER_CAPTION
        # YouTube Shorts UI safe zones: avoid right-side action buttons (like/comment) and bottom metadata (title/channel)
        margin_x = round(width * (0.12 if wide else 0.12))
        margin_bottom = round(height * (0.085 if wide else 0.28))
        margin_top = round(height * 0.095)
        lines = [
            "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}",
            "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding",
            # the picture fills the whole 9:16 frame; text sits within YouTube Shorts mobile safe zones:
            f"Style: Caption,Arial,{font_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},2,2,{margin_x},{margin_x},{margin_bottom},1",
            f"Style: Title,Arial,{title_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},2,8,{margin_x},{margin_x},{margin_top},1",
            f"Style: Callout,Arial,{round(font_size * 0.95)},&H00FFFFFF,&H000000FF,&H00007AFF,&H80000000,-1,0,0,0,100,100,0,0,3,{max(10, round(font_size * 0.28))},0,7,{margin_x},{margin_x},{round(height * 0.07)},1",
            "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
        total = max((shot.start + shot.duration for shot in shots), default=0.0)
        if title:
            lines.append(f"Dialogue: 1,0:00:00.00,{_ass_time(total)},Title,,0,0,0,,{self._title_text(title, highlight)}")
        for shot in shots:
            if shot.callout and wide:
                lines.append(f"Dialogue: 3,{_ass_time(shot.start + 0.25)},{_ass_time(shot.start + shot.duration)},Callout,,0,0,0,,{_ass_escape(shot.callout)}")
        for shot in shots:
            shot_end = shot.start + shot.duration
            words = [{**word, "roman": word.get("roman") or caption_word(word["text"])} for word in shot.words]
            words = [word for word in words if word["roman"]]
            if words:
                words[0]["roman"] = words[0]["roman"][:1].upper() + words[0]["roman"][1:]
            chunks: list[list[dict]] = []
            for word in words:
                if not chunks or len(chunks[-1]) >= per_caption or word["start"] - chunks[-1][-1]["end"] > 0.35:
                    chunks.append([])
                chunks[-1].append(word)
            for chunk_index, chunk in enumerate(chunks):
                following = chunks[chunk_index + 1][0]["start"] if chunk_index + 1 < len(chunks) else None
                for position, word in enumerate(chunk):
                    start = word["start"]
                    if position + 1 < len(chunk):
                        end = chunk[position + 1]["start"]
                    else:
                        end = word["end"] + 0.12
                        if following is not None:
                            end = min(end, following)
                    end = min(end, shot_end)
                    if end <= start:
                        continue
                    accent = ORANGE if shot.emphasis in ("number", "reveal") else YELLOW
                    text = " ".join(
                        f"{accent}{POP}{_ass_escape(item['roman'])}{NORMAL_SCALE}{WHITE}" if index == position else _ass_escape(item["roman"])
                        for index, item in enumerate(chunk)
                    )
                    lines.append(f"Dialogue: 2,{_ass_time(start)},{_ass_time(end)},Caption,,0,0,0,,{text}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text("\n".join(lines), encoding="utf-8-sig")

    def _render_shot(self, shot: Shot, index: int, width: int, height: int, clip: Path, frames: int) -> None:
        if shot.video and shot.pose and shot.studio:  # the clip plays on a TV in the studio and BINK stands beside it, bobbing a little as if he is explaining
            tv_w, tv_h, border = round(width * 0.615), round(height * 0.615), round(height * 0.011)
            tv_x, tv_y = round(width * 0.068), round(height * 0.14)
            bink_h = round(height * 0.72)
            bink_x, bink_y = round(width * 0.70), height - bink_h - round(height * 0.02)
            still = shot.video.suffix.lower() in (".jpg", ".jpeg", ".png")  # a diagram: shown whole, never cropped, on a blurred copy of itself
            frame = f"setsar=1,pad={tv_w + 2 * border}:{tv_h + 2 * border}:{border}:{border}:color=0xFF7A00"
            if still:
                tv_graph = (f"[1:v]split[s1][s2];[s1]scale={tv_w}:{tv_h}:force_original_aspect_ratio=increase,crop={tv_w}:{tv_h},gblur=sigma=40,eq=brightness=0.04[blurred];"
                            f"[s2]scale={tv_w}:{tv_h}:force_original_aspect_ratio=decrease:flags=lanczos[sharp];[blurred][sharp]overlay=(W-w)/2:(H-h)/2,{frame}[tv]")
            else:
                tv_graph = f"[1:v]" + (f"crop={shot.video_crop}," if shot.video_crop else "") + f"scale={tv_w}:{tv_h}:force_original_aspect_ratio=increase:flags=lanczos,crop={tv_w}:{tv_h},{frame}[tv]"
            graph = (
                f"[0:v]scale={width}:{height},drawbox=x={tv_x + 14}:y={tv_y + 16}:w={tv_w + 2 * border}:h={tv_h + 2 * border}:color=black@0.22:t=fill[bg];"
                f"{tv_graph};[bg][tv]overlay={tv_x}:{tv_y}[scene];"
                f"[2:v]hflip,scale=-1:{bink_h}:flags=lanczos,format=rgba[bink];"
                f"[scene][bink]overlay=x={bink_x}:y='{bink_y}+{round(height * 0.007)}*sin(2*PI*t/1.9)':format=auto,{_look_filters(shot, frames)},fps={FPS},format=yuv420p"
            )
            _run([
                self.ffmpeg, "-y", "-loop", "1", "-i", str(shot.studio), *(["-loop", "1"] if still else ["-stream_loop", "-1", "-ss", f"{shot.video_start:.3f}"]), "-i", str(shot.video), "-loop", "1", "-i", str(shot.pose),
                "-filter_complex", graph, "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-bf", "0", "-r", str(FPS), "-an", str(clip),
            ], f"Rendering studio shot {shot.number}")
            return
        if shot.video:  # real footage: fill the frame, start at the chosen second, loop if the clip is shorter than the shot
            _run([
                self.ffmpeg, "-y", "-stream_loop", "-1", "-ss", f"{shot.video_start:.3f}", "-i", str(shot.video),
                "-vf", (f"crop={shot.video_crop}," if shot.video_crop else "") + f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height},{_look_filters(shot, frames)},fps={FPS},format=yuv420p,setsar=1",
                "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-bf", "0", "-r", str(FPS), "-an", str(clip),
            ], f"Rendering stock shot {shot.number}")
            return
        kind = shot.motion or ("impact" if shot.impact else MOTIONS[(index + (2 if shot.punch_in else 0)) % len(MOTIONS)])

        x, y = _motion_expressions(kind, frames, width, height, shot.motion_intensity)
        overscan = _overscan(kind, shot.motion_intensity)
        depth_move = kind in ("push_in", "pull_out")
        amount = 0.03 + 0.075 * max(0.0, min(1.0, shot.motion_intensity)) if depth_move else 0.0

        # Keep the picture sharp: the close look and the push-in shrink until the
        # picture is blown up no more than MAX_UPSCALE (a 1344 px picture in a
        # 1920 px video is already 1.43x before any zoom).
        zoom = shot.zoom
        size = _picture_size(shot.image)
        if size and size[0] > 0 and size[1] > 0:
            base = max(width / size[0], height / size[1])
            zoom = max(1.0, min(zoom, MAX_UPSCALE / (base * overscan * (1 + amount))))
            if depth_move and base * overscan * zoom * (1 + amount) > MAX_UPSCALE:
                amount = max(0.02, MAX_UPSCALE / (base * overscan * zoom) - 1)

        if zoom > 1:  # look at the chosen part of the picture (crop keeps the window inside the picture)
            x = f"{x}+(in_w-out_w)*({shot.focus_x:.2f}-0.5)"
            y = f"{y}+(in_h-out_h)*({shot.focus_y:.2f}-0.5)"

        render_width, render_height = width * RENDER_SCALE, height * RENDER_SCALE

        # Fixed overscan provides room for a reframe but never changes during the
        # shot. Cropping at 2x and downsampling gives half-pixel camera precision.
        overscan_width = max(render_width, round(render_width * overscan * zoom / 2) * 2)

        overscan_height = max(render_height, round(render_height * overscan * zoom / 2) * 2)

        if depth_move:
            last = max(1, frames - 1)
            progress = f"(0.5-0.5*cos(PI*min(n/{last},1)))"
            depth = f"1+{amount:.4f}*{progress}" if kind == "push_in" else f"1+{amount:.4f}*(1-{progress})"
            dynamic = f"scale=w='trunc(iw*({depth})/2)*2':h='trunc(ih*({depth})/2)*2':eval=frame:flags=lanczos"
            crop_x = f"(in_w-out_w)*{shot.focus_x:.3f}"
            crop_y = f"(in_h-out_h)*{shot.focus_y:.3f}"
            graph = (
                f"scale={overscan_width}:{overscan_height}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"{dynamic},crop={render_width}:{render_height}:x='{crop_x}':y='{crop_y}',"
                f"scale={width}:{height}:flags=lanczos,{_look_filters(shot, frames)},fps={FPS},format=yuv420p"
            )
        else:
            graph = (
                f"scale={overscan_width}:{overscan_height}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={render_width}:{render_height}:x='{x}':y='{y}',"
                f"scale={width}:{height}:flags=lanczos,{_look_filters(shot, frames)},fps={FPS},format=yuv420p"
            )
        _run([
            self.ffmpeg, "-y", "-loop", "1", "-i", str(shot.image), "-vf", graph, "-frames:v", str(frames),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-bf", "0", "-r", str(FPS), "-an", str(clip),
        ], f"Rendering shot {shot.number}")

    def render(self, *, title: str, highlight: str = "", shots: list[Shot], audio: Path, resolution: str, project_root: Path, overlay: bool = True) -> tuple[Path, float]:
        self.require_tools()
        width, height = [int(value) for value in resolution.split("x")]
        renders = project_root / "renders"
        renders.mkdir(parents=True, exist_ok=True)
        clips = [renders / f"shot_{shot.number:03d}_{shot.render_key}_{RENDER_VERSION}.mp4" for shot in shots]
        # every cut lands on the frame nearest to where the voice says it should, so picture, captions and sound effects stay on one clock
        bounds = [round(shot.start * FPS) for shot in shots] + [round((shots[-1].start + shots[-1].duration) * FPS)]
        frame_counts = [max(1, bounds[i + 1] - bounds[i]) for i in range(len(shots))]
        with ThreadPoolExecutor(max_workers=4) as pool:
            for future in [pool.submit(self._render_or_reuse_shot, shot, index, width, height, clip, frame_counts[index]) for index, (shot, clip) in enumerate(zip(shots, clips))]:
                future.result()

        concat_file = renders / "concat.txt"
        concat_file.write_text("\n".join("file '" + clip.as_posix().replace("'", "'\\''") + "'" for clip in clips), encoding="utf-8")
        joined = renders / "joined.mp4"
        _run([self.ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(joined)], "Joining shots")

        final = project_root / "final.mp4"
        partial = project_root / "final.rendering.mp4"
        partial.unlink(missing_ok=True)  # leftover of a render that was stopped midway
        total = sum(frame_counts) / FPS
        video_filter = f"fade=t=out:st={max(0.0, total - 0.6):.2f}:d=0.6"
        if overlay:  # the Shorts look: title and word-by-word captions on the picture (long videos pass overlay=False)
            subtitles = project_root / "subtitles" / "captions.ass"
            self.write_subtitles(title, highlight, shots, subtitles, width, height)
            escaped_ass = subtitles.as_posix().replace(":", r"\:").replace("'", r"\'")
            fonts_dir = self.fonts_dir.as_posix().replace(":", r"\:").replace("'", r"\'")
            video_filter += f",ass='{escaped_ass}':fontsdir='{fonts_dir}'"
        _run([
            self.ffmpeg, "-y", "-i", str(joined), "-i", str(audio),
            "-vf", video_filter,
            # YouTube-friendly master: high quality (crf 17), High profile, 2-second keyframes, 320k AAC
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(FPS * 2), "-bf", "2",
            "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(partial),
        ], "Final render", timeout=4 * 3600)  # a 2K render of a long video takes well over the usual 15 minutes
        try:
            duration = self.validate(partial, expected=total)
            os.replace(partial, final)  # final.mp4 only ever appears when it is complete and checked
        finally:
            partial.unlink(missing_ok=True)
        return final, duration

    def validate(self, path: Path, expected: float | None = None) -> float:
        result = subprocess.run(
            [self.ffprobe, "-v", "error", "-show_entries", "format=duration", "-show_streams", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        if result.returncode != 0:
            detail = result.stderr[-1000:]
            if "moov atom not found" in detail or "Invalid data found" in detail:
                raise RuntimeError("Render stopped midway, so the video file is incomplete. Press Continue to render again.")
            raise RuntimeError("The final video could not be checked. Press Continue to render again.")
        payload = json.loads(result.stdout)
        streams = payload.get("streams", [])
        if not any(stream.get("codec_type") == "video" for stream in streams):
            raise RuntimeError("Final MP4 has no video stream")
        if not any(stream.get("codec_type") == "audio" for stream in streams):
            raise RuntimeError("Final MP4 has no audio stream")
        duration = float(payload.get("format", {}).get("duration", 0))
        if duration <= 0:
            raise RuntimeError("Final MP4 has invalid duration")
        if expected is not None and abs(duration - expected) > 1.5:
            raise RuntimeError(f"Final MP4 duration {duration:.2f}s differs from timeline {expected:.2f}s")
        return duration
