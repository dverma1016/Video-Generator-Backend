"""Deterministic post-production direction for animation-first videos.

The image, voice and music pipelines stay untouched. This module turns each spoken
beat into an editable camera/grade/transition decision and keeps that plan beside
the project so a creator can change it and render again without regenerating assets.
"""
import hashlib
import json
import re
from pathlib import Path

PLAN_FILE = "editing_plan.json"
VERSION = 1

MOTIONS = ("hold", "pan_left", "pan_right", "drift_up", "drift_down", "push_in", "pull_out", "impact")
TRANSITIONS = ("cut", "soft_fade", "flash", "dip_black")
GRADES = ("cinematic", "warm", "cool", "noir", "vivid")
ATMOSPHERES = ("clean", "film_grain", "vignette", "dramatic")


def _source_hash(beats: list[dict], timeline: dict) -> str:
    source = [{"number": beat["number"], "text": beat.get("text", ""), "delivery": beat.get("delivery", ""), "impact": beat.get("impact", False), "span": timeline.get("beats", {}).get(beat["number"], {})} for beat in beats]
    return hashlib.sha1(json.dumps(source, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _decision(beat: dict, span: dict, index: int, section_changed: bool) -> dict:
    text = beat.get("text", "")
    delivery = beat.get("delivery", "").lower()
    lower = text.lower()
    duration = max(0.5, float(span.get("end", 0)) - float(span.get("start", 0)))
    question = "?" in text or any(word in lower for word in ("क्यों", "कैसे", "क्या", "why", "how", "what"))
    quiet = any(word in delivery for word in ("whisper", "soft", "sad", "calm", "low", "serious"))
    urgent = bool(beat.get("impact")) or any(word in delivery for word in ("urgent", "shout", "shock", "intense", "angry", "surprise"))
    numeric = bool(re.search(r"\d|प्रतिशत|करोड़|लाख|million|billion|percent", lower))

    if urgent:
        motion, transition, grade, atmosphere, energy = "impact", "flash", "vivid", "dramatic", 0.92
        reason = "Impact/reveal: fast emphasis, flash and a stronger grade"
    elif quiet:
        motion, transition, grade, atmosphere, energy = "push_in", "soft_fade", "cool", "vignette", 0.28
        reason = "Quiet delivery: a slow push keeps attention on the emotion"
    elif question:
        motion, transition, grade, atmosphere, energy = "pull_out", "cut", "cinematic", "clean", 0.52
        reason = "Question: reveal more of the frame while the idea opens up"
    elif section_changed:
        motion, transition, grade, atmosphere, energy = "push_in", "dip_black", "cinematic", "film_grain", 0.62
        reason = "New section: a clear visual reset with a controlled push"
    else:
        motion = ("pan_right", "hold", "drift_up", "pan_left", "push_in", "drift_down")[index % 6]
        transition, grade, atmosphere, energy = "cut", "warm" if index % 4 == 0 else "cinematic", "film_grain", 0.45
        reason = "Balanced documentary motion selected from the narration rhythm"

    emphasis = "number" if numeric else "reveal" if urgent else "question" if question else "keyword"
    return {
        "beat": beat["number"],
        "start": round(float(span.get("start", 0)), 3),
        "end": round(float(span.get("end", duration)), 3),
        "duration": round(duration, 3),
        "motion": motion,
        "intensity": energy,
        "transition": transition,
        "grade": grade,
        "atmosphere": atmosphere,
        "emphasis": emphasis,
        "reason": reason,
        "text": text,
    }


def create(beats: list[dict], timeline: dict) -> dict:
    decisions = []
    previous_section = None
    for index, beat in enumerate(beats):
        section = beat.get("section")
        decisions.append(_decision(beat, timeline["beats"].get(beat["number"], {}), index, index > 0 and section != previous_section))
        previous_section = section
    return {
        "version": VERSION,
        "source": _source_hash(beats, timeline),
        "style": "cinematic_animation",
        "generated": True,
        "decisions": decisions,
        "summary": summary(decisions),
    }


def summary(decisions: list[dict]) -> dict:
    return {
        "beats": len(decisions),
        "animated": sum(item.get("motion") != "hold" for item in decisions),
        "impact_moments": sum(item.get("transition") == "flash" for item in decisions),
        "section_transitions": sum(item.get("transition") == "dip_black" for item in decisions),
        "average_intensity": round(sum(float(item.get("intensity", 0)) for item in decisions) / max(1, len(decisions)) * 100),
    }


def load_or_create(root: Path, beats: list[dict], timeline: dict) -> dict:
    path = root / PLAN_FILE
    source = _source_hash(beats, timeline)
    fresh = create(beats, timeline)
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            overrides = {int(item["beat"]): item for item in saved.get("decisions", []) if item.get("custom")}
            for item in fresh["decisions"]:
                if item["beat"] in overrides:
                    custom = overrides[item["beat"]]
                    item.update({key: custom[key] for key in ("motion", "intensity", "transition", "grade", "atmosphere", "emphasis", "reason", "custom") if key in custom})
            fresh["generated"] = not bool(overrides)
        except (OSError, ValueError, TypeError, KeyError):
            pass
    fresh["source"] = source
    fresh["summary"] = summary(fresh["decisions"])
    path.write_text(json.dumps(fresh, ensure_ascii=False, indent=2), encoding="utf-8")
    return fresh


def read(root: Path) -> dict | None:
    path = root / PLAN_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def update(root: Path, beat: int, changes: dict) -> dict:
    plan = read(root)
    if not plan:
        raise FileNotFoundError(PLAN_FILE)
    decision = next((item for item in plan["decisions"] if int(item["beat"]) == beat), None)
    if decision is None:
        raise IndexError(beat)
    allowed = {
        "motion": MOTIONS, "transition": TRANSITIONS, "grade": GRADES,
        "atmosphere": ATMOSPHERES, "emphasis": ("keyword", "number", "reveal", "question", "none"),
    }
    for key, choices in allowed.items():
        if key in changes:
            if changes[key] not in choices:
                raise ValueError(f"Unknown {key}: {changes[key]}")
            decision[key] = changes[key]
    if "intensity" in changes:
        decision["intensity"] = round(max(0.0, min(1.0, float(changes["intensity"]))), 2)
    decision["custom"] = True
    decision["reason"] = "Creator-adjusted direction"
    plan["generated"] = False
    plan["summary"] = summary(plan["decisions"])
    (root / PLAN_FILE).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def apply(shots: list, plan: dict) -> None:
    decisions = {int(item["beat"]): item for item in plan.get("decisions", [])}
    seen: set[int] = set()
    for shot in shots:
        decision = decisions.get(int(shot.beat))
        if not decision:
            continue
        first = shot.beat not in seen
        seen.add(shot.beat)
        shot.motion = decision["motion"] if first else ("push_in" if decision["motion"] == "hold" else decision["motion"])
        shot.motion_intensity = float(decision["intensity"])
        shot.transition = decision["transition"] if first else "cut"
        shot.grade = decision["grade"]
        shot.atmosphere = decision["atmosphere"]
        shot.emphasis = decision["emphasis"]
        key = f"{shot.motion}|{shot.motion_intensity}|{shot.transition}|{shot.grade}|{shot.atmosphere}|{shot.emphasis}"
        shot.render_key = hashlib.sha1(key.encode()).hexdigest()[:8]
