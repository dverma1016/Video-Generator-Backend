"""Finds broken pictures of a video (extra fingers, melted shapes, garbled letters, a wrong-looking character, blank pictures) with Gemini's free vision.

Six pictures go into one numbered contact sheet, so 144 pictures cost only 24 requests. The checker is careful: it flags a picture only when it is clearly broken,
and when Gemini is busy or out of quota it simply skips (the video never waits for it)."""
import base64
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import httpx

CHECK_FILE = "check.json"
TILE = 6
PROMPT = (
    "You check cartoon pictures for a friendly educational YouTube video. The picture below is a sheet of {count} tiles; each tile has a big white number in its top-left corner. "
    "The channel host BINK is a friendly young Indian cartoon storyteller with warm medium-brown skin, large dark-brown eyes, thick black eyebrows, a three-shape black hair quiff, an orange overshirt, cream spark-emblem T-shirt, navy trousers and cream sneakers. "
    "For every tile decide if it is OK or BAD. Mark BAD only when it is clearly broken: extra, missing or melted fingers or limbs, two heads or merged bodies, garbled or unreadable fake letters and numbers, "
    "smeared or melted shapes, a duplicated or impossible object, several pictures or comic panels inside one tile (a collage or a character sheet), the same person drawn twice in one scene, BINK looking very different from the description, a blank or almost black picture, or anything not suitable for all ages. "
    "A simple flat cartoon style, simple faces and a plain background are fine and are OK. "
    'Reply with JSON only: {{"tiles": [{{"tile": 1, "ok": true, "problem": ""}}, ...]}} with one entry for every tile number; "problem" is a few plain English words when not ok.'
)


def _read(root: Path) -> dict:
    path = root / CHECK_FILE
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return {"results": data.get("results", {}), "retries": data.get("retries", {}), "last_problems": data.get("last_problems", {})}


def _write(root: Path, data: dict) -> None:
    (root / CHECK_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def results(root: Path) -> dict[str, str]:
    """picture file name -> what is wrong with it ('' or missing: fine)."""
    return _read(root)["results"]


def forget(root: Path, name: str, accept: bool = False) -> None:
    """A picture was made again (or replaced by the user's own): check it again. `accept` marks the user's own picture as fine."""
    data = _read(root)
    data["results"].pop(name, None)
    data["retries"].pop(name, None)
    if accept:
        data["results"][name] = ""
    _write(root, data)


def _tile_size(path: Path) -> tuple[int, int]:
    """640x360 tiles for 16:9 pictures, 360x640 for 9:16 ones (unreadable means 16:9)."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            width, height = image.size
    except Exception:
        return 640, 360
    return (360, 640) if height > width else (640, 360)


def contact_sheet(ffmpeg: str, fonts: Path, folder: Path, names: list[str], destination: Path) -> None:
    font = (fonts / "arialbd.ttf").as_posix().replace(":", "\\:")
    tile_w, tile_h = _tile_size(folder / names[0]) if names else (640, 360)  # a Short's tall pictures get tall tiles, so they are not shrunk
    inputs, parts = [], []
    for index, name in enumerate(names):
        inputs += ["-i", str(folder / name)]
        parts.append(f"[{index}:v]scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease,pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2,"
                     f"drawtext=fontfile='{font}':text='{index + 1}':fontsize=54:fontcolor=white:box=1:boxcolor=black@0.75:boxborderw=8:x=10:y=10[t{index}]")
    columns = 3
    layout = "|".join(f"{(i % columns) * tile_w}_{(i // columns) * tile_h}" for i in range(len(names)))
    graph = ";".join(parts) + ";" + "".join(f"[t{i}]" for i in range(len(names))) + f"xstack=inputs={len(names)}:layout={layout}:fill=black"
    result = subprocess.run([ffmpeg, "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-frames:v", "1", "-q:v", "3", str(destination)], capture_output=True, text=True, timeout=120, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"The contact sheet could not be made: {result.stderr[-160:]}")


def judge(key: str, model: str, sheet: Path, count: int, notes: str = "") -> dict[int, str]:
    """tile number -> problem ('' is fine). Raises RuntimeError when Gemini cannot answer."""
    body = {"contents": [{"role": "user", "parts": [{"text": PROMPT.format(count=count) + notes}, {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(sheet.read_bytes()).decode()}}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    try:
        response = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=75)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Gemini did not answer in time ({type(exc).__name__})") from exc
    if response.status_code >= 400:
        raise RuntimeError(f"Gemini could not check the pictures ({response.status_code})")
    parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    text = re.sub(r"^```(?:json)?|```$", "", "".join(part.get("text", "") for part in parts).strip(), flags=re.MULTILINE).strip()
    try:
        tiles = json.loads(text).get("tiles", [])
    except (ValueError, AttributeError) as exc:
        raise RuntimeError("Gemini's answer about the pictures could not be read") from exc
    found: dict[int, str] = {}
    for item in tiles:
        if isinstance(item, dict) and isinstance(item.get("tile"), int):
            found[item["tile"]] = "" if item.get("ok", True) else (str(item.get("problem", "")).strip()[:80] or "looks broken")
    return found


GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
MISMATCH = "does not show: "  # a picture that is fine but shows something else than its line: flagged for the user, never made again by itself
MATCH_NOTE = (
    " Each tile also has a short note of what it SHOULD show (below). If a tile is not broken but clearly shows something else entirely than its note "
    "(another subject, another place), mark it not ok and start `problem` with the words 'does not show: ' followed by what is missing. "
    "Judge only the main subject and the place: the art style, the mascot, the lighting, the camera angle and small details never count, and when in doubt the tile is OK.\n"
)


def _read_tiles(text: str) -> dict[int, str]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        tiles = json.loads(text).get("tiles", [])
    except (ValueError, AttributeError) as exc:
        raise RuntimeError("The answer about the pictures could not be read") from exc
    found: dict[int, str] = {}
    for item in tiles:
        if isinstance(item, dict) and isinstance(item.get("tile"), int):
            found[item["tile"]] = "" if item.get("ok", True) else (str(item.get("problem", "")).strip()[:90] or "looks broken")
    return found


def judge_groq(key: str, model: str, sheet: Path, count: int, notes: str = "") -> dict[int, str]:
    """The same check with Groq's free vision model (used when Gemini is busy, slow or has no key)."""
    picture = "data:image/jpeg;base64," + base64.b64encode(sheet.read_bytes()).decode()
    body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"}, "max_completion_tokens": 900,
            "messages": [{"role": "user", "content": [{"type": "text", "text": PROMPT.format(count=count) + notes}, {"type": "image_url", "image_url": {"url": picture}}]}]}
    try:
        response = httpx.post(GROQ_URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=90)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Groq did not answer in time ({type(exc).__name__})") from exc
    if response.status_code >= 400:
        raise RuntimeError(f"Groq could not check the pictures ({response.status_code})")
    return _read_tiles((response.json().get("choices") or [{}])[0].get("message", {}).get("content", ""))


def check(root: Path, names: list[str], ffmpeg: str, fonts: Path, key: str, model: str, groq_key: str = "", groq_model: str = "", expected: dict[str, str] | None = None) -> dict[str, str]:
    """Check these pictures (names in root/images). Returns name -> problem for those that were answered; pictures Gemini did not answer are left out."""
    answered: dict[str, str] = {}
    gemini_down = False
    folder = root / "images"
    for start in range(0, len(names), TILE):
        group = names[start:start + TILE]
        sheet = root / "images" / "_check_sheet.jpg"
        contact_sheet(ffmpeg, fonts, folder, group, sheet)
        notes = (MATCH_NOTE + "\n".join(f"Tile {i}: {expected[name][:150]}" for i, name in enumerate(group, start=1) if expected.get(name))) if expected else ""
        try:
            try:
                if not key or gemini_down:
                    raise RuntimeError("Gemini is skipped")
                verdict = judge(key, model, sheet, len(group), notes)
            except RuntimeError:
                gemini_down = True  # busy, slow or out of quota: Groq's vision model checks this sheet and the rest
                if not groq_key:
                    raise
                verdict = judge_groq(groq_key, groq_model, sheet, len(group), notes)
        except RuntimeError:
            break  # nobody can check right now: the pictures answered so far count, the rest are checked another time
        finally:
            sheet.unlink(missing_ok=True)
        for index, name in enumerate(group, start=1):
            if index in verdict:
                answered[name] = verdict[index]
    return answered


def review(root: Path, names: list[str], ffmpeg: str, fonts: Path, key: str, model: str, groq_key: str = "", groq_model: str = "", expected: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """Check the pictures that were not checked yet. Returns (bad ones that may be made again, bad ones that stay flagged because they were already made again once)."""
    data = _read(root)
    todo = [name for name in names if name not in data["results"] and (root / "images" / name).is_file()]
    if not todo:
        return [], []
    answered = check(root, todo, ffmpeg, fonts, key, model, groq_key, groq_model, expected)
    redo, flagged = [], []
    for name, problem in answered.items():
        data["results"][name] = problem
        if problem and not problem.lower().startswith(MISMATCH.strip()) and data["retries"].get(name, 0) < 1:
            data["retries"][name] = data["retries"].get(name, 0) + 1
            data["results"].pop(name)  # it is checked again after the new picture is made
            redo.append(name)
        elif problem:
            flagged.append(name)
    _write(root, data)
    return redo, flagged


# ---------------------------------------------------------------- the strict check (one beat at a time, with the references)
STRICT_PROMPT = (
    "You check pictures of a cartoon YouTube video for CLEAR mistakes only. Look at the image below. "
    "Picture A (top left) and picture B (top right, if present) are a wide shot and a close shot of the SAME moment of the video. "
    "The strip at the bottom, if present, shows REFERENCE sheets of the recurring characters and objects (each is labelled): they are the correct look and are NOT checked themselves.\n"
    "What A and B must show: {expected}\n{extra}"
    "A picture is NOT ok only when it has one of these clear, obvious mistakes that any viewer would notice at once:\n"
    "- the same character, mascot or person drawn twice in one picture\n"
    "- several pictures inside one picture: comic panels, an inset, a picture-in-picture, a split screen or a collage\n"
    "- readable written words, letters or numbers\n"
    "- badly broken body: an extra or missing arm, leg or head, a melted face\n"
    "- a completely different main thing than its reference or the description (for example a rocket or a space station instead of the dish-shaped spacecraft)\n"
    "- a room and outer space mixed into one impossible place, or the same planet drawn twice\n"
    "- ONLY when a REQUIRED FEELING is given above: a face that clearly shows the opposite feeling (for example smiling or laughing in a sad, scary, painful or serious moment). Write it as 'wrong feeling: ...'\n"
    "- ONLY when MUST STILL BE TRUE is given above: one of those things is clearly NOT shown (for example the person should still be trapped under the rock but stands free, or the rock is gone). Write it as 'continuity: ...'\n"
    "Everything else is fine and must NOT be listed: other pose or expression details, colours, light, small shape details, camera angle, art style, small extra details. When in doubt the picture is ok.\n"
    'Reply with JSON only: {{"A": {{"ok": true, "problems": []}}, "B": {{"ok": true, "problems": []}}}} (leave out "B" when there is no picture B). '
    "Every problem is a few plain English words."
)


@dataclass
class Reference:
    label: str  # for example "BINK" or "Voyager 1"
    path: Path


@dataclass
class BeatItem:
    names: list[str]  # the beat's picture files in root/images (wide, then close)
    expected: str  # what they must show
    references: list[Reference] = field(default_factory=list)
    extra: str = ""  # more things to check for this beat


class CheckUnavailable(RuntimeError):
    """No checker could answer: the pictures stay unchecked and the project tries again later (it never goes on unchecked)."""


def _probe_size(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(path) as image:
            return image.size
    except Exception:
        return 1344, 768


def beat_sheet(ffmpeg: str, fonts: Path, pictures: list[Path], references: list[Reference], destination: Path) -> None:
    """The beat's pictures side by side and big (A, B), with the reference sheets in a labelled strip below them."""
    font = (fonts / "arialbd.ttf").as_posix().replace(":", "\\:")
    width, height = _probe_size(pictures[0])
    tile_w, tile_h = (432, 768) if height > width else (768, 432)
    inputs, parts, labels = [], [], []
    for index, (picture, label) in enumerate(zip(pictures, "AB")):
        inputs += ["-i", str(picture)]
        parts.append(f"[{index}:v]scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease,pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2,"
                     f"drawtext=fontfile='{font}':text='{label}':fontsize=44:fontcolor=yellow:box=1:boxcolor=black@0.8:boxborderw=8:x=10:y=10[p{index}]")
        labels.append(f"[p{index}]")
    top_w = tile_w * len(pictures)
    graph = ";".join(parts) + ";" + "".join(labels) + (f"hstack=inputs={len(labels)}[top]" if len(labels) > 1 else "null[top]")
    if references:
        ref_h, ref_w, offset = 260, top_w // len(references), len(pictures)
        ref_parts, ref_labels = [], []
        for index, reference in enumerate(references):
            inputs += ["-i", str(reference.path)]
            text = re.sub(r"[^A-Za-z0-9 ]", "", f"REFERENCE {reference.label}")[:40]
            ref_parts.append(f"[{offset + index}:v]scale={ref_w}:{ref_h}:force_original_aspect_ratio=decrease,pad={ref_w}:{ref_h}:(ow-iw)/2:(oh-ih)/2:color=gray,"
                             f"drawtext=fontfile='{font}':text='{text}':fontsize=22:fontcolor=white:box=1:boxcolor=black@0.8:boxborderw=5:x=6:y=6[r{index}]")
            ref_labels.append(f"[r{index}]")
        graph += ";" + ";".join(ref_parts) + ";" + "".join(ref_labels) + (f"hstack=inputs={len(ref_labels)}" if len(ref_labels) > 1 else "null")
        graph += f",pad={top_w}:{ref_h}:0:0:color=gray[refs];[top][refs]vstack"
    else:
        graph += ";[top]null"
    result = subprocess.run([ffmpeg, "-y", "-loglevel", "error", *inputs, "-filter_complex", graph, "-frames:v", "1", "-q:v", "3", str(destination)], capture_output=True, text=True, timeout=120, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"The check picture could not be made: {result.stderr[-200:]}")


def _parse_strict(text: str, count: int) -> dict[str, list[str]]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise RuntimeError("The answer about the pictures could not be read") from exc
    found: dict[str, list[str]] = {}
    for label in "AB"[:count]:
        item = data.get(label) if isinstance(data, dict) else None
        if not isinstance(item, dict):
            raise RuntimeError(f"The answer did not judge picture {label}")
        problems = [str(problem).strip()[:90] for problem in item.get("problems", []) if str(problem).strip()]
        found[label] = [] if item.get("ok", False) and not problems else (problems or ["looks wrong"])
    return found


RETRY_WAITS = (20, 45, 90)  # seconds between the tries of one question when the service is busy or its per-minute limit is reached
GROQ_GAP = 25.0  # Groq's free vision model takes about 7,000 input tokens a minute and one check is about 2,800: one question every 25 seconds stays under it
_down_until: dict[str, float] = {}  # a checker whose daily quota is used up is skipped until then (monotonic time)
_last_call: dict[str, float] = {}


def _seconds(text: str) -> float:
    """Groq's reset times: '15.862s', '1m26.4s', '120ms'."""
    total = 0.0
    for number, unit in re.findall(r"([\d.]+)(ms|s|m|h)", text or ""):
        total += float(number) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total


def _remember_limits(name: str, response: httpx.Response) -> None:
    """Wait before the next question only when the per-minute token allowance is nearly used (one check needs about 3,000 tokens)."""
    import time
    remaining = response.headers.get("x-ratelimit-remaining-tokens", "")
    if remaining.isdigit() and int(remaining) < 3200:
        _last_call[name] = time.monotonic() + _seconds(response.headers.get("x-ratelimit-reset-tokens", "")) + 1
    elif name == "Groq" and not remaining:
        _last_call[name] = time.monotonic() + GROQ_GAP  # no numbers in the answer: stay safely under the limit
    else:
        _last_call[name] = 0.0


def _post(url: str, headers: dict, body: dict, name: str, fast: bool = False) -> httpx.Response:
    """One question, asked again (with growing pauses, or the wait the service asks for) while the service is busy or rate limited.
    A used-up DAILY quota is not asked again: that checker is skipped for an hour (or as long as the service says).
    `fast`: when there are other models to ask, a busy one is not waited for at all: it is skipped for a while and the next model answers."""
    import time
    if _down_until.get(name, 0) > time.monotonic():
        raise RuntimeError(f"{name} has no quota left right now")
    last = ""
    for wait in ((None,) if fast else (*RETRY_WAITS, None)):
        free_at = _last_call.get(name, -1e9)  # when the service said its per-minute allowance is free again (Groq tells it with every answer)
        if free_at > time.monotonic():
            time.sleep(free_at - time.monotonic())
        try:
            response = httpx.post(url, headers=headers, json=body, timeout=90)
        except httpx.HTTPError as exc:
            last = f"{name} did not answer in time ({type(exc).__name__})"
        else:
            _remember_limits(name, response)
            if response.status_code < 400:
                return response
            last = f"{name} could not check the pictures ({response.status_code})"
            text = response.text.lower()
            asked = response.headers.get("retry-after", "")
            if response.status_code == 429 and ("exceeded your current quota" in text or "per day" in text or "requests per day" in text):
                _down_until[name] = time.monotonic() + max(3600 if not asked.replace(".", "", 1).isdigit() else float(asked), 60)
                raise RuntimeError(f"{name} has no quota left today")
            if response.status_code not in (408, 429, 500, 502, 503, 504):
                raise RuntimeError(last)
            if fast:  # skip this model for a while (a busy model usually stays busy for minutes) and let the next one answer
                _down_until[name] = time.monotonic() + (60 if response.status_code == 429 else 600)
                raise RuntimeError(last)
            if wait is not None and asked.replace(".", "", 1).isdigit():
                wait = min(90, max(wait, float(asked)))
        if wait is None:
            break
        time.sleep(wait)
    raise RuntimeError(last)


def ask_gemini(key: str, model: str, sheet: Path, prompt: str, count: int) -> dict[str, list[str]]:
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(sheet.read_bytes()).decode()}}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    response = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key}, body, f"Gemini {model}", fast=True)
    parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
    return _parse_strict("".join(part.get("text", "") for part in parts), count)


def checkers(key: str, models: str, groq_key: str, groq_model: str) -> list[tuple]:
    """Who checks, in order: every Gemini model in `models` (comma separated; each has its own free quota), then Groq. The first that answers is used."""
    found = [(ask_gemini, key, model.strip()) for model in models.split(",") if key and model.strip()]
    return found + ([(ask_groq, groq_key, groq_model)] if groq_key else [])


def ask_groq(key: str, model: str, sheet: Path, prompt: str, count: int) -> dict[str, list[str]]:
    picture = "data:image/jpeg;base64," + base64.b64encode(sheet.read_bytes()).decode()
    body = {"model": model, "temperature": 0, "response_format": {"type": "json_object"}, "max_completion_tokens": 900,
            "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": picture}}]}]}
    response = _post(GROQ_URL, {"Authorization": f"Bearer {key}"}, body, "Groq")
    return _parse_strict((response.json().get("choices") or [{}])[0].get("message", {}).get("content", ""), count)


def _json_answer(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.MULTILINE).strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def ask_vision(image: Path, prompt: str, key: str, models: str, groq_key: str = "", groq_model: str = "") -> dict:
    """Any question about one picture with a JSON answer: every Gemini model in `models` (each has its own free quota), then Groq. Raises CheckUnavailable when nobody answers."""
    data = base64.b64encode(image.read_bytes()).decode()
    for model in [m.strip() for m in models.split(",") if key and m.strip()]:
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": data}}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
        try:
            response = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key}, body, f"Gemini {model}", fast=True)
            parts = (response.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            return _json_answer("".join(part.get("text", "") for part in parts))
        except (RuntimeError, ValueError):
            continue
    if groq_key:
        body = {"model": groq_model, "temperature": 0, "response_format": {"type": "json_object"}, "max_completion_tokens": 1500,
                "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}}]}]}
        try:
            response = _post(GROQ_URL, {"Authorization": f"Bearer {groq_key}"}, body, "Groq")
            return _json_answer((response.json().get("choices") or [{}])[0].get("message", {}).get("content", ""))
        except (RuntimeError, ValueError):
            pass
    raise CheckUnavailable("Neither Gemini nor Groq could look at the picture right now")


def judge_beat(item: BeatItem, root: Path, ffmpeg: str, fonts: Path, key: str, model: str, groq_key: str, groq_model: str) -> dict[str, str]:
    """name -> '' (fine) or its problems. Both checkers look when both are there (two opinions): a picture is fine only when neither finds a problem."""
    sheet = root / "images" / f"_check_{item.names[0][:-4]}.jpg"  # one file per beat: several beats are checked at the same time
    pictures = [root / "images" / name for name in item.names]
    beat_sheet(ffmpeg, fonts, pictures, item.references, sheet)
    prompt = STRICT_PROMPT.format(expected=item.expected[:400], extra=item.extra)
    verdicts: list[dict[str, list[str]]] = []
    try:
        for ask, k, m in checkers(key, model, groq_key, groq_model):
            if not k:
                continue
            try:
                verdicts.append(ask(k, m, sheet, prompt, len(pictures)))
            except RuntimeError:
                continue
            break  # one look by one checker is enough (Groq only when Gemini cannot answer): the check stays quick
    finally:
        sheet.unlink(missing_ok=True)
    if not verdicts:
        raise CheckUnavailable("Neither Gemini nor Groq could check the pictures right now")
    return {name: "; ".join(dict.fromkeys(problem for verdict in verdicts for problem in verdict.get(label, []) if is_clear(problem)))[:240] for name, label in zip(item.names, "AB")}


CLEAR = re.compile(
    r"twice|\btwo (bink|mascot|character|copies|planets|people)|double|duplicat|copy of|second (bink|mascot|character)|extra (arm|leg|head|hand|finger|limb|figure|bink|mascot|character|person)"
    r"|missing (an? )?(arm|leg|head)|melted|smeared|panel|inset|collage|split screen|split-screen|picture.in.picture|character.sheet"
    r"|readable|written|words|letters|numbers|text|label"
    r"|room and (outer )?space|room .*space .*(mixed|impossible)|impossible place|same planet"
    r"|(not|doesn't|does not) match (the|its)? ?reference|wrong (spacecraft|shape)|incorrect (spacecraft|shape)|(spacecraft|voyager).{0,20}(shape|incorrect|wrong)|rocket|space station"
    r"|wrong feeling|continuity:",
    re.IGNORECASE,
)


def is_clear(problem: str) -> bool:
    """Only clear, obvious mistakes make a picture be made again; a model's remarks on pose, expression, a missing cap or a missing mascot do not."""
    return bool(CLEAR.search(problem))


CONFIRM_NOTE = (
    "\nLook again very carefully and calmly. Report a problem ONLY when you are certain it is really visible in the picture; when in doubt the picture is ok. "
    "Colours that look warmer or darker because of the scene's light are fine."
)


def review_strict(root: Path, items: list[BeatItem], ffmpeg: str, fonts: Path, key: str, model: str, groq_key: str = "", groq_model: str = "",
                  max_retries: int = 2, progress=None, on_redo=None, workers: int = 1) -> tuple[list[str], list[str], bool]:
    """Check every beat whose pictures were not checked yet (or were made again). Returns (pictures to make again, pictures that stay flagged for the user, finished).
    When nobody can check, `finished` is False: what was found so far is still returned (those pictures are made again) and the rest is checked on the next try.
    `on_redo(names)` is called right after a beat with problems is judged (it removes those pictures at once), so a check that is stopped half way never judges an old bad picture again."""
    data = _read(root)
    todo = [item for item in items if any(name not in data["results"] for name in item.names) and all((root / "images" / name).is_file() for name in item.names)]
    redo, flagged = [], []
    answers: dict[int, dict[str, str] | None] = {}
    if workers > 1 and len(todo) > 1:  # several beats at once (each checker model has its own quota): the group is judged in parallel, then handled in order
        from concurrent.futures import ThreadPoolExecutor

        def one(item: BeatItem) -> dict[str, str] | None:
            try:
                return judge_beat(item, root, ffmpeg, fonts, key, model, groq_key, groq_model)
            except CheckUnavailable:
                return None

        with ThreadPoolExecutor(max_workers=workers) as pool:
            answers = dict(enumerate(pool.map(one, todo)))
    try:
        for index, item in enumerate(todo, start=1):
            if progress:
                progress(index, len(todo), item)
            try:
                verdict = answers[index - 1] if answers else judge_beat(item, root, ffmpeg, fonts, key, model, groq_key, groq_model)
                if verdict is None:
                    raise CheckUnavailable("nobody could check this beat")
            except CheckUnavailable:
                return redo, flagged, False
            again = []
            for name, problem in verdict.items():
                data["results"][name] = problem
                if problem and data["retries"].get(name, 0) < max_retries:
                    data["retries"][name] = data["retries"].get(name, 0) + 1
                    data["results"].pop(name)  # checked again once the new picture is made
                    data["last_problems"][name] = problem
                    again.append(name)
                elif problem:
                    flagged.append(name)
            _write(root, data)
            redo += again
            if again and on_redo:
                on_redo(again)
    finally:
        _write(root, data)
    return redo, flagged, True


def last_problems(root: Path) -> dict[str, str]:
    """What the checker found in the previous version of each picture (the next version is asked to avoid it)."""
    return _read(root)["last_problems"]


REAL_PROMPT = (
    "You check a REAL photo, diagram or video frame that will be shown on a TV screen in an educational video. It must clearly show: {wish}\n"
    "Answer ok=false when it shows something else, is an old engraving or a scan of a printed page that is hard to read, is mostly text or labels, is blurry or tiny, "
    'or a normal viewer would not understand what it shows. Reply with JSON only: {{"A": {{"ok": true, "problems": []}}}}.'
)


def judge_real(path: Path, wish: str, root: Path, ffmpeg: str, key: str, model: str, groq_key: str, groq_model: str) -> str:
    """'' when a real picture or clip frame shows what the beat needs, otherwise why not. Raises CheckUnavailable when nobody can answer."""
    still = root / "images" / "_check_real.jpg"
    start = ["-ss", "1"] if path.suffix == ".mp4" else []
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", *start, "-i", str(path), "-vf", "scale='min(1280,iw)':-2", "-frames:v", "1", "-q:v", "3", str(still)], capture_output=True, timeout=60, check=False)
    if not still.is_file():
        return "the file could not be read"
    prompt = REAL_PROMPT.format(wish=wish[:300])
    try:
        for ask, k, m in checkers(key, model, groq_key, groq_model):
            if not k:
                continue
            try:
                return "; ".join(ask(k, m, still, prompt, 1)["A"])
            except RuntimeError:
                continue
    finally:
        still.unlink(missing_ok=True)
    raise CheckUnavailable("Neither Gemini nor Groq could check the real pictures right now")
