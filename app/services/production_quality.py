"""Editorial scorecards, a visual bible, and final technical QC for long videos."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from .explainer_story import flat_beats
from .llm import Providers, ask_json


QUALITY_FILE = "quality_report.json"
QC_FILE = "final_qc.json"


class Category(BaseModel):
    name: str
    score: int = Field(ge=0, le=100)
    finding: str = ""


class QualityReview(BaseModel):
    score: int = Field(ge=0, le=100)
    critical_issues: list[str] = []
    categories: list[Category] = []
    strongest_moment: str = ""
    fixes: list[str] = []


QUALITY_PROMPT = """You are the senior showrunner and fact editor of a Hindi long-form YouTube explainer.
Score the COMPLETE script, not its intentions. Be strict but practical. The passing standard is publication quality.
Evaluate these categories: title/thumbnail promise, first-30-second hook, narrative progression, re-hooks/open loops,
evidence and claim safety, natural dialogue/language, plain words (no jargon), emotional variation, visual potential, and ending/payoff.
Plain words: a general Indian audience must understand every line on first hearing. Any technical, medical or academic term
(for example sinoatrial node, ventral striatum, ion channels, neurotransmitter) must be explained in the same line with an everyday analogy,
and at most one such term may appear per section.
A critical issue is an unsupported precise statistic/quote, a misleading central claim, an unfinished story, unsafe content,
a hook that promises something the script never answers, a first line that is a greeting or an introduction instead of the hook,
or any technical, medical or academic term in the first 30 seconds (about the first 5 beats of a long video, the first 7 beats of a Short). Give fixes that identify exact beat numbers when possible.
The total score must reflect the category findings; 85+ means ready for pictures. Reply with JSON only."""


class VisualBible(BaseModel):
    art_direction: str
    palette: list[str] = []
    lighting: str = ""
    camera_language: str = ""
    depth_rules: list[str] = []
    locations: list[str] = []
    recurring_motifs: list[str] = []
    continuity_rules: list[str] = []
    forbidden: list[str] = []
    diagram_style: str = ""


VISUAL_PROMPT = """You are the visual director of one polished 16:9 cartoon explainer. Create ONE compact visual bible for the full video.
It must make independently generated scenes feel like one film: a controlled palette, stable period/location details, foreground-middle-background depth,
lighting continuity, camera variety, recurring motifs, and explicit forbidden anachronisms or generic AI imagery.
Do not change the established character descriptions. Reply with JSON only."""


def _script_text(script: dict) -> str:
    lines = [f"TITLE: {script.get('title', '')}", f"HOOK: {script.get('hook', '')}", f"SETTING: {script.get('setting', '')}"]
    lines += [f"{beat['number']}: {beat['text']} | VISUAL: {beat.get('image_prompt', '')}" for beat in flat_beats(script)]
    return "\n".join(lines)


def review(root: Path, script: dict, providers: Providers, force: bool = False) -> dict:
    path = root / QUALITY_FILE
    if path.is_file() and not force:
        return json.loads(path.read_text(encoding="utf-8"))
    beats = flat_beats(script)
    try:
        report = QualityReview.model_validate_json(ask_json(providers, QUALITY_PROMPT, _script_text(script), QualityReview.model_json_schema())).model_dump()
        report["available"] = True
    except Exception as exc:
        # A service outage must not permanently trap a week-long project. Rules still provide a visible provisional report.
        duplicates = len(beats) - len({re.sub(r"\W+", " ", beat["text"].lower()).strip() for beat in beats})
        long_lines = sum(len(beat["text"].split()) > 28 for beat in beats)
        score = max(0, 82 - duplicates * 5 - long_lines * 2 - (12 if not script.get("hook") else 0))
        report = {
            "score": score, "critical_issues": [], "categories": [], "strongest_moment": "",
            "fixes": [f"Full AI showrunner review was unavailable ({str(exc)[:120]}). Press Review again before approval."],
            "available": False,
        }
    report["passed"] = bool(report.get("available") and report["score"] >= 85 and not report.get("critical_issues"))
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def visual_bible(script: dict, providers: Providers) -> dict:
    existing = script.get("visual_bible")
    if isinstance(existing, dict) and existing.get("art_direction"):
        return existing
    try:
        bible = VisualBible.model_validate_json(ask_json(providers, VISUAL_PROMPT, _script_text(script), VisualBible.model_json_schema())).model_dump()
    except Exception:
        bible = VisualBible(
            art_direction="Polished cinematic editorial cartoon with clean shapes, tactile painted backgrounds and consistent proportions",
            palette=["warm amber", "deep teal", "cream", "charcoal"], lighting="One motivated warm key light with soft cool shadows",
            camera_language="Alternate establishing, medium, close detail and reaction shots; avoid repeating the same eye-level framing",
            depth_rules=["Every scene has foreground, middle ground and background", "Keep the main subject readable at phone size"],
            continuity_rules=["Keep the same clothes, props, architecture, weather and time of day within one scene"],
            forbidden=["garbled text", "modern objects in historical scenes", "generic empty backgrounds"],
            diagram_style="Simple labelled-looking shapes without generated text; use clean cutaways and colour coding",
        ).model_dump()
    script["visual_bible"] = bible
    return bible


def bible_prompt(script: dict) -> str:
    bible = script.get("visual_bible") or {}
    if not bible:
        return ""
    # only the look (style, colours, light): the camera, depth and location notes name things like "split-screen", "telescope domes" or "Bink" and made every picture a collage of the same place
    return (
        f"Visual style for every scene: {bible.get('art_direction', '')}. Palette: {', '.join(bible.get('palette', []))}. "
        f"Lighting: {bible.get('lighting', '')}. One single picture per scene, never a split screen or collage. "
        f"Continuity: {'; '.join(bible.get('continuity_rules', []))}. "
        f"Never show: {'; '.join(bible.get('forbidden', []))}."
    )


def final_qc(video: Path, ffprobe: str, ffmpeg: str, expected_duration: float) -> dict:
    checks: list[dict] = []
    try:
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,width,height", "-of", "json", str(video)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        data = json.loads(probe.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        data = {}
        checks.append({"name": "file probe", "ok": False, "detail": str(exc)[:120]})
    streams = data.get("streams", [])
    duration = float((data.get("format") or {}).get("duration", 0) or 0)
    size = int((data.get("format") or {}).get("size", 0) or 0)
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), {})
    checks += [
        {"name": "video stream", "ok": bool(video_stream), "detail": f"{video_stream.get('width', 0)}x{video_stream.get('height', 0)}"},
        {"name": "audio stream", "ok": any(item.get("codec_type") == "audio" for item in streams), "detail": "audio track present"},
        {"name": "duration", "ok": duration > 0 and abs(duration - expected_duration) <= max(2.0, expected_duration * 0.02), "detail": f"{duration:.1f}s; expected {expected_duration:.1f}s"},
        {"name": "file size", "ok": size > 1_000_000, "detail": f"{size / 1_000_000:.1f} MB"},
    ]
    # Scan without re-encoding. This catches accidental black gaps, long silence and clipping before the user watches the review render.
    try:
        scan = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(video), "-vf", "blackdetect=d=1.5:pix_th=0.05", "-af", "silencedetect=n=-45dB:d=2.5,volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, timeout=300, check=False,
        )
        log = scan.stderr
        black = re.findall(r"black_duration:([0-9.]+)", log)
        silence = re.findall(r"silence_duration: ([0-9.]+)", log)
        peak = re.search(r"max_volume: ([-0-9.]+) dB", log)
        checks += [
            {"name": "black frames", "ok": not black, "detail": "none" if not black else f"{len(black)} long black segment(s)"},
            {"name": "long silence", "ok": not silence, "detail": "none" if not silence else f"{len(silence)} segment(s) over 2.5s"},
            {"name": "audio peak", "ok": bool(peak) and float(peak.group(1)) <= -0.1, "detail": f"{peak.group(1)} dB" if peak else "not measured"},
        ]
    except (OSError, subprocess.TimeoutExpired) as exc:
        checks.append({"name": "playback scan", "ok": False, "detail": str(exc)[:120]})
    result = {"passed": all(item["ok"] for item in checks), "checks": checks, "duration": round(duration, 2), "requires_human_review": True}
    (video.parent / QC_FILE).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result
