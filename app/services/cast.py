"""The people of a story: who they are, how they look (so they look the same in every picture) and how they sound (so each one has a voice of their own).

1. `find_cast` reads the script once and lists the recurring human characters: name, the name as the narration writes it, gender, age and ONE fixed look
   (face, hair, clothes), plus the beats each one is seen in and who speaks each quoted line.
2. Every character gets a "character sheet" picture (`characters/<id>.jpg`). The user sees it at the script step and can make a new one or change the look.
   ONE full-body front view cut out of the sheet (`characters/<id>_front.png`) is sent as a reference with every picture that character is in (the whole sheet
   would be copied: many copies, its smile, its standing pose); the sheet itself goes to the picture checker. The look is written into the prompt, and the
   face and body of each moment come from the story continuity (`continuity.py`).
3. In the voice step a quoted line (“...”) is spoken by that character's own voice; the rest of the line stays with the narrator.

A script without people (most science explainers) has an empty cast and nothing changes for it."""
import re
from pathlib import Path

from pydantic import BaseModel

MAX_CAST = 4
QUOTE = re.compile(r"[“\"]([^”\"]{2,})[”\"]")
SHEET_STYLE = (  # a full model sheet: the pictures then take only the look from it and draw the pose and feeling each scene needs
    "A professional character model sheet for an animated film, polished cartoon style with thick clean outlines and flat colours, on a plain light grey background. "
    "It shows ONE and the same character many times, identical face, hair and clothes in every drawing, arranged in three neat rows with space between the drawings: "
    "TOP ROW: full-body turnaround with a calm neutral face and the mouth closed - front view (the first, on the far left), three-quarter view, side profile, back view. "
    "MIDDLE ROW: six head-and-shoulder close-ups with clearly different expressions - neutral, happy smile, sad, frightened, shocked with open mouth, angry. "
    "BOTTOM ROW: six full-body action poses - walking, running, sitting on a bench, kneeling, lying on the ground, pointing at something. "
    "No text, no labels, no letters, no numbers, no logos, no watermark."
)
SHEET_SIZE = (1344, 768)  # wide, so every view, face and pose has room
PERSON_WORDS = re.compile(r"\b(he|his|him|she|her|man|woman|boy|girl|person|people|engineer|husband|wife|mother|father|son|daughter|family|couple|worker|farmer|figure|silhouette)\b", re.I)


class Person(BaseModel):
    name: str  # in English letters
    spoken_name: str = ""  # exactly as the narration writes it (for example टॉम)
    gender: str = "male"  # male or female
    age: str = "adult"  # child, young, adult or old
    look: str = ""  # ONE fixed look in English: face, hair, build, clothes with their colours
    beats: list[int] = []  # the beats in which this person is seen


class Line(BaseModel):
    beat: int
    speaker: str  # the `name` of the person who says the quoted words of that beat


class Cast(BaseModel):
    people: list[Person] = []
    lines: list[Line] = []


PROMPT = f"""You are the casting director of a cartoon explainer video. You get the narration beat by beat (number: line).

List the HUMAN characters of the story that are seen in at least two beats (at most {MAX_CAST}). The narrator and the viewer ("you") are never characters; crowds, "people", "scientists" in general and real historical persons who are only mentioned are never characters. A script that only explains things has no characters: return empty lists.
For each character: `name` (English letters), `spoken_name` (exactly as the narration writes the name, in its script), `gender` (male or female), `age` (child, young, adult or old), `look`: ONE fixed look in English that an illustrator can repeat exactly: face shape, hair colour and style, build, and the clothes with their colours, fitting the time and place of the story; the person's nationality and ethnicity always match the story's country and era (a Japanese engineer of 1945 looks East Asian and wears 1940s Japanese work clothes) (25 to 40 words, no actions, no emotions), and `beats`: the numbers of ALL beats in which this character is seen in the picture (also when only "he", "she" or "they" is said).
`lines`: for every beat that contains quoted speech (“...”), who says it: the `name` of one character. When a quote has no "said" part, it is said by whoever is talking in that conversation at that moment.
Reply with JSON only."""


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "person"


def find_cast(beats: list[dict], providers) -> dict:
    """{'people': [{id, name, spoken_name, gender, age, look, beats, variant}], 'lines': {beat number: person id}}. Empty when the story has no people."""
    from .llm import ask_json
    lines = [f"{beat['number']}: {' '.join(beat['text'].split())[:260]}" for beat in beats]
    last: Exception | None = None
    cast = Cast()
    for _ in range(3):  # the free model sometimes answers with an empty or broken JSON: ask again
        try:
            cast = Cast.model_validate_json(ask_json(providers, PROMPT, "\n".join(lines), Cast.model_json_schema()))
            last = None
            break
        except (RuntimeError, ValueError) as exc:
            last = exc
    if last is not None:
        raise RuntimeError(f"The characters could not be listed: {str(last)[:160]}")
    return clean_cast(cast, beats)


def clean_cast(cast: Cast, beats: list[dict]) -> dict:
    numbers = {beat["number"] for beat in beats}
    people, ids = [], {}
    for person in cast.people:
        seen = sorted({n for n in person.beats if n in numbers})
        look = " ".join(person.look.split())[:400]
        if len(seen) < 2 or not look or not person.name.strip() or len(people) >= MAX_CAST:
            continue
        identifier = slug(person.name)
        if identifier in ids.values():
            continue
        ids[person.name.strip().lower()] = identifier
        people.append({"id": identifier, "name": person.name.strip()[:40], "spoken_name": person.spoken_name.strip()[:40], "gender": "female" if person.gender.lower().startswith("f") else "male",
                       "age": person.age.lower() if person.age.lower() in ("child", "young", "adult", "old") else "adult", "look": look, "beats": seen, "variant": 0})
    quoted = {beat["number"] for beat in beats if QUOTE.search(beat["text"])}
    spoken = {line.beat: ids[line.speaker.strip().lower()] for line in cast.lines if line.beat in quoted and line.speaker.strip().lower() in ids}
    return {"people": people, "lines": {str(number): spoken[number] for number in sorted(spoken)}}


def apply_written_cast(cast: dict, written: list[dict], beats: list[dict]) -> dict:
    """The CHARACTERS the writer listed in the script win over the model's guess: their look, gender and age are used as written,
    and a listed person the model missed is added (seen in the beats that name them or where they speak)."""
    cast = {"people": list(cast.get("people", [])), "lines": dict(cast.get("lines", {}))}
    for person in written:
        names = {n.lower() for n in (person.get("name", ""), person.get("spoken_name", "")) if n}
        seen = sorted({beat["number"] for beat in beats if any(n and n in beat["text"].lower() for n in names) or str(beat.get("speaker_hint", "")).lower() in names})
        match = next((p for p in cast["people"] if p["name"].lower() in names or p.get("spoken_name", "").lower() in names
                      or any(n in p["name"].lower() or (p.get("spoken_name") and n in p["spoken_name"].lower()) for n in names if len(n) > 2)), None)
        if match:
            match.update({key: person[key] for key in ("gender", "age") if person.get(key)})
            if person.get("look"):
                match["look"] = person["look"]
            match["beats"] = sorted(set(match.get("beats", [])) | set(seen))
        elif seen and len(cast["people"]) < MAX_CAST:
            cast["people"].append({"id": slug(person["name"]), "name": person["name"], "spoken_name": person.get("spoken_name", ""), "gender": person.get("gender", "male"),
                                   "age": person.get("age", "adult"), "look": person.get("look") or f"a {person.get('age', 'adult')} {person.get('gender', 'male')} person", "beats": seen, "variant": 0})
    return cast


def apply_speaker_hints(cast: dict, beats: list[dict]) -> dict:
    """A script that names who says a line (`Name: words` in a Short script) wins over the model's guess of the speaker."""
    people = cast.get("people", [])
    for beat in beats:
        hint = str(beat.get("speaker_hint", "")).strip().lower()
        if not hint:
            continue
        person = next((p for p in people if hint in (p["name"].lower(), p.get("spoken_name", "").lower()) or hint in p.get("spoken_name", "").lower().split()), None)
        if person:
            cast.setdefault("lines", {})[str(beat["number"])] = person["id"]
    return cast


def sheet_prompt(person: dict) -> str:
    extra = ("", " A slightly different face and hairstyle than before.", " Different colours for the clothes than before.")[person.get("variant", 0) % 3]
    return f"{SHEET_STYLE} The character: a {person['age']} {person['gender']} person. {person['look']}.{extra}"


def sheet_path(root: Path, person: dict) -> Path:
    return root / "characters" / f"{person['id']}.jpg"


def people_in(script: dict, number: int) -> list[dict]:
    return [person for person in (script.get("cast") or {}).get("people", []) if number in person.get("beats", [])]


def people_in_picture(script: dict, beat: dict) -> list[dict]:
    """The story's people that this beat's PICTURE shows: listed for the beat, and named in the picture text, speaking the line, or the picture shows a person at all.
    (The cast list marks every beat a person is talked about; a picture of a mushroom cloud must not get the hero pasted into it.)"""
    picture = f"{beat.get('image_prompt', '')} {beat.get('picture', '')}".lower()
    speaker = str((script.get("cast") or {}).get("lines", {}).get(str(beat["number"]), ""))
    shown = []
    for person in people_in(script, beat["number"]):
        named = any(len(part) > 2 and part.lower() in picture for part in (person["name"], *person["name"].split(), person.get("spoken_name", "")) if part)
        if named or person["id"] == speaker or PERSON_WORDS.search(picture):
            shown.append(person)
    return shown


def front_path(root: Path, person: dict) -> Path:
    return root / "characters" / f"{person['id']}_front.png"


def _blobs(mask):
    """(labels, boxes): every connected group of True cells (4-neighbours) gets the number i + 1 in `labels`; boxes[i] is its (left, top, right, bottom)."""
    import numpy as np
    height, width = mask.shape
    labels = np.zeros(mask.shape, dtype=np.int32)
    boxes = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if labels[y0, x0]:
            continue
        number = len(boxes) + 1
        labels[y0, x0] = number
        stack = [(y0, x0)]
        left, top, right, bottom = x0, y0, x0, y0
        while stack:
            y, x = stack.pop()
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < height and 0 <= nx < width and mask[ny, nx] and not labels[ny, nx]:
                    labels[ny, nx] = number
                    stack.append((ny, nx))
        boxes.append((int(left), int(top), int(right) + 1, int(bottom) + 1))
    return labels, boxes


def front_view(root: Path, person: dict) -> Path | None:
    """ONE full-body view of the character, cut out of the model sheet: the picture model copies whatever it is given, so a whole sheet
    (many copies, a smiling face, a standing pose) gets pasted into a sad or dramatic scene. The tallest drawings are the full-body views;
    the top-left one of them is the front view. Everything else of the sheet is painted over with the background, so no part of a
    neighbouring drawing comes along. None when there is no sheet or no clear single drawing."""
    target = front_path(root, person)
    sheet = sheet_path(root, person)
    if target.is_file() and (not sheet.is_file() or target.stat().st_mtime >= sheet.stat().st_mtime):
        return target
    if not sheet.is_file():
        return None
    try:
        import numpy as np
        from PIL import Image
        with Image.open(sheet) as image:
            picture = image.convert("RGB")
        scale = 4  # the drawings are found on a small copy (quick), then cut from the full picture
        cols, rows = picture.width // scale, picture.height // scale
        full = np.asarray(picture.crop((0, 0, cols * scale, rows * scale))).astype(np.int16)
        small = np.asarray(picture.resize((cols, rows))).astype(np.int16)
        corners = np.concatenate([small[:5, :5].reshape(-1, 3), small[:5, -5:].reshape(-1, 3), small[-5:, :5].reshape(-1, 3), small[-5:, -5:].reshape(-1, 3)])
        background = np.median(corners, axis=0)
        labels, boxes = _blobs(np.abs(small - background).sum(axis=2) > 60)
        sizes = [(box[2] - box[0]) * (box[3] - box[1]) for box in boxes]
        found = [(number + 1, box) for number, box in enumerate(boxes) if sizes[number] > 60]
        if not found:
            return None
        tallest = max(box[3] - box[1] for _, box in found)
        if tallest < rows * 0.25:  # no body drawing on the sheet
            return None
        band = max(1, int(rows * 0.15))
        number, (left, top, right, bottom) = min(((n, box) for n, box in found if box[3] - box[1] >= tallest * 0.8), key=lambda item: (item[1][1] // band, item[1][0]))
        own = labels == number
        counts = own.sum(axis=1)
        for y in range(top + (bottom - top) // 2, bottom):  # a head drawn just under the feet can touch them: cut at the thin joint
            if counts[y] <= 2:
                own[y:] = False
                bottom = y
                break
        own[:, :left] = False
        own[:, right:] = False
        grown = own.copy()  # a little margin, so the outline is not cut
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1)):
            grown |= np.roll(own, (dy, dx), axis=(0, 1))
        keep = np.repeat(np.repeat(grown, scale, axis=0), scale, axis=1)
        cut = np.where(keep[..., None], full, background.astype(np.int16)).astype(np.uint8)
        pad = 6
        box = (max(0, (left - pad) * scale), max(0, (top - pad) * scale), min(cols * scale, (right + pad) * scale), min(rows * scale, (bottom + pad) * scale))
        crop = Image.fromarray(cut).crop(box)
        if crop.width > crop.height * 1.1:  # two drawings grew into one: not a single view
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        crop.save(target)
        return target
    except Exception:
        return None


def reference_of(root: Path, person: dict) -> Path | None:
    """The picture sent to the picture model for this person: the single front view. Never the whole sheet: the picture model would copy every drawing of it into the scene."""
    return front_view(root, person)


# ---------------------------------------------------------------- the drawings of a sheet, one at a time
# The sheet is only the character's catalogue. Every drawing on it (each view, each face, each pose) is cut out on its own, a vision model names
# what each one shows once, and every picture gets ONLY the one drawing that its moment needs: the frightened face for a frightened close-up,
# the kneeling body for a kneeling scene, else the front view. A back view, or a drawing with a prop on it (the bench of "sitting on a bench"), is never sent.
EXPRESSIONS = {  # the feeling of a moment -> the face on the sheet
    "frightened": ("fear", "afraid", "fright", "scared", "terrif", "panic", "horror", "petrif", "trembl", "dread", "alarm"),
    "shocked": ("shock", "stunned", "disbelief", "gasp", "jaw drop", "open mouth", "astonish", "surprise"),
    "sad": ("sad", "tear", "cry", "grief", "sorrow", "despair", "hopeless", "weep", "mourn", "heartbr", "exhaust", "weary", "tired", "pain", "suffer"),
    "angry": ("angry", "anger", "furious", "rage", "frown", "annoy"),
    "worried": ("worr", "anxious", "nervous", "tense", "concern", "uneasy", "doubt"),
    "determined": ("determin", "resolute", "focused", "grim", "brave", "courage"),
    "happy": ("smil", "happy", "joy", "laugh", "relief", "grin", "delight", "cheer", "proud"),
}
POSES = {  # what the body does -> the pose on the sheet
    "lying": ("lying", "lies ", "lay ", "sprawl", "on his back", "on her back", "collapsed", "flat on"),
    "kneeling": ("kneel", "on his knees", "on her knees"),
    "sitting": ("sit", "seated", "huddl"),
    "crouching": ("crouch", "squat", "hunch"),
    "running": ("run", "sprint", "flee", "rushing"),
    "walking": ("walk", "stroll", "trudg", "step"),
    "pointing": ("point",),
}
NEAR_POSES = {"kneeling": ("crouching",), "crouching": ("kneeling",), "walking": ("standing",)}
PARTS_PROMPT = (
    "The picture shows numbered drawings that were cut out of ONE cartoon character's model sheet. For EVERY number answer:\n"
    "- framing: full_body (head to feet), upper_body (head and chest, cut at the waist or higher) or head (head and neck only)\n"
    "- view: front, three_quarter, side or back\n"
    "- expression: neutral, happy, sad, frightened, shocked, angry, worried or determined\n"
    "- pose: standing, walking, running, sitting, kneeling, lying, crouching, pointing or other\n"
    "- props: true when anything besides the character is drawn (a bench, a chair, a box, the ground, a second person), else false\n"
    "- broken: true when the drawing itself is broken (an extra or missing arm, leg or head, melted face, odd eyes), else false\n"
    'Reply with JSON only: {"parts": [{"number": 1, "framing": "full_body", "view": "front", "expression": "neutral", "pose": "standing", "props": false, "broken": false}]} with one entry for every number.'
)


def parts_path(root: Path, person: dict) -> Path:
    return root / "characters" / f"{person['id']}_parts.json"


def _cut_parts(root: Path, person: dict) -> list[dict]:
    """Every single drawing of the sheet, cut out on its own (the rest painted with the background): [{'file', 'box'}], top row first, left to right."""
    import numpy as np
    from PIL import Image
    sheet = sheet_path(root, person)
    with Image.open(sheet) as image:
        picture = image.convert("RGB")
    scale = 4
    cols, rows = picture.width // scale, picture.height // scale
    full = np.asarray(picture.crop((0, 0, cols * scale, rows * scale))).astype(np.int16)
    small = np.asarray(picture.resize((cols, rows))).astype(np.int16)
    corners = np.concatenate([small[:5, :5].reshape(-1, 3), small[:5, -5:].reshape(-1, 3), small[-5:, :5].reshape(-1, 3), small[-5:, -5:].reshape(-1, 3)])
    background = np.median(corners, axis=0)
    ink = np.abs(small - background).sum(axis=2) > 60
    joined = ink.copy()  # the loose pieces of one drawing (a strand of hair, a shoe) are joined to it; drawings further apart stay apart
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (2, 0), (-2, 0), (0, 2), (0, -2), (1, 1), (-1, -1), (1, -1), (-1, 1)):
        joined |= np.roll(ink, (dy, dx), axis=(0, 1))
    labels, boxes = _blobs(joined)
    found = [(number + 1, box) for number, box in enumerate(boxes)
             if (box[3] - box[1]) >= rows * 0.12 and (box[2] - box[0]) * (box[3] - box[1]) >= cols * rows * 0.004]
    found.sort(key=lambda item: ((item[1][1] + item[1][3]) / 2, item[1][0]))
    lines: list[list[tuple[int, tuple]]] = []  # drawings whose middles are at about the same height are one row of the sheet
    for item in found:
        middle = (item[1][1] + item[1][3]) / 2
        if lines and abs(middle - sum((b[1] + b[3]) / 2 for _, b in lines[-1]) / len(lines[-1])) < rows * 0.15:
            lines[-1].append(item)
        else:
            lines.append([item])
    ordered = [item for line in lines for item in sorted(line, key=lambda it: it[1][0])]
    target_dir = sheet.parent
    for old in target_dir.glob(f"{person['id']}_part_*.png"):
        old.unlink(missing_ok=True)
    parts = []
    for index, (number, (left, top, right, bottom)) in enumerate(ordered, start=1):
        own = (labels == number) & ink
        grown = own.copy()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1)):
            grown |= np.roll(own, (dy, dx), axis=(0, 1))
        grown[:, :max(0, left - 1)] = False
        grown[:, right + 1:] = False
        keep = np.repeat(np.repeat(grown, scale, axis=0), scale, axis=1)
        cut = np.where(keep[..., None], full, background.astype(np.int16)).astype(np.uint8)
        pad = 6
        box = (max(0, (left - pad) * scale), max(0, (top - pad) * scale), min(cols * scale, (right + pad) * scale), min(rows * scale, (bottom + pad) * scale))
        name = f"{person['id']}_part_{index:02d}.png"
        Image.fromarray(cut).crop(box).save(target_dir / name)
        parts.append({"file": name, "box": list(box)})
    return parts


def _parts_contact(folder: Path, parts: list[dict], destination: Path) -> None:
    """The cut drawings side by side, numbered, for the vision model."""
    from PIL import Image, ImageDraw, ImageFont
    tile, columns = 300, 6
    rows = (len(parts) + columns - 1) // columns
    canvas = Image.new("RGB", (tile * min(columns, len(parts)), tile * rows), "white")
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("arialbd.ttf", 40)
    except OSError:
        font = ImageFont.load_default()
    for index, part in enumerate(parts):
        with Image.open(folder / part["file"]) as image:
            picture = image.convert("RGB")
        picture.thumbnail((tile - 20, tile - 20))
        x, y = (index % columns) * tile, (index // columns) * tile
        canvas.paste(picture, (x + (tile - picture.width) // 2, y + (tile - picture.height) // 2))
        draw.rectangle((x + 4, y + 4, x + 58, y + 52), fill="black")
        draw.text((x + 10, y + 6), str(index + 1), fill="yellow", font=font)
    canvas.save(destination, quality=90)


def sheet_parts(root: Path, person: dict, ask=None) -> list[dict]:
    """The named drawings of this person's sheet (cut and named once per sheet, kept in characters/<id>_parts.json).
    `ask(picture, prompt) -> dict` names them (a vision model); without it, or when nobody can answer, the drawings stay unnamed and only the front view is used."""
    sheet = sheet_path(root, person)
    if not sheet.is_file():
        return []
    store = parts_path(root, person)
    import json
    saved: dict = json.loads(store.read_text(encoding="utf-8")) if store.is_file() else {}
    stamp = sheet.stat().st_mtime
    if saved.get("sheet_mtime") != stamp:
        try:
            saved = {"sheet_mtime": stamp, "named": False, "parts": _cut_parts(root, person)}
        except Exception:
            return []
        store.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    if not saved.get("named") and ask and saved.get("parts"):
        contact = sheet.parent / f"_{person['id']}_parts_check.jpg"
        try:
            _parts_contact(sheet.parent, saved["parts"], contact)
            answer = ask(contact, PARTS_PROMPT)
            named = {item.get("number"): item for item in answer.get("parts", []) if isinstance(item, dict)}
            for number, part in enumerate(saved["parts"], start=1):
                item = named.get(number) or {}
                part.update({key: str(item.get(key, "")).strip().lower() for key in ("framing", "view", "expression", "pose")})
                part["props"], part["broken"] = bool(item.get("props")), bool(item.get("broken"))
            saved["named"] = bool(named)
            store.write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:  # nobody could name them now: the front view is used, and naming is tried again next time
            pass
        finally:
            contact.unlink(missing_ok=True)
    return saved.get("parts", []) if saved.get("named") else []


def feeling_of(text: str) -> str:
    text = (text or "").lower()
    return next((name for name, words in EXPRESSIONS.items() if any(word in text for word in words)), "")


def pose_of(text: str) -> str:
    text = f" {(text or '').lower()} "
    return next((name for name, words in POSES.items() if any(word in text for word in words)), "")


def pick_reference(root: Path, person: dict, face: str = "", body: str = "", close_up: bool = False, ask=None) -> Path | None:
    """The ONE drawing of this person's sheet that this moment needs: for a close-up of the face the head with the matching feeling,
    for a sitting, kneeling, lying or running moment that pose, otherwise the plain front view. Never the whole sheet, never a back view or a drawing with a prop."""
    parts = [part for part in sheet_parts(root, person, ask) if part.get("view") != "back" and not part.get("props") and not part.get("broken")
             and (root / "characters" / part["file"]).is_file()]
    feeling, pose = feeling_of(face), pose_of(body)
    by_view = lambda part: {"front": 0, "three_quarter": 1, "side": 2}.get(part.get("view", ""), 3)  # noqa: E731
    choice = None
    if parts and close_up:
        heads = sorted((p for p in parts if p.get("framing") in ("head", "upper_body")), key=by_view)
        choice = next((p for p in heads if feeling and p.get("expression") == feeling), None) or next((p for p in heads if p.get("expression") == "neutral"), None) or (heads[0] if heads else None)
    if parts and not choice and pose:
        near = {pose, *NEAR_POSES.get(pose, ())}  # a kneeling body named "crouching" by the namer is still the right body
        full = sorted((p for p in parts if p.get("framing") == "full_body"), key=lambda p: (p.get("pose") != pose, by_view(p)))
        choice = next((p for p in full if p.get("pose") in near), None)
    if parts and not choice:
        standing = sorted((p for p in parts if p.get("framing") == "full_body" and p.get("pose") in ("standing", "")), key=by_view)
        choice = next((p for p in standing if p.get("expression") == feeling), None) if feeling else None
        choice = choice or (standing[0] if standing else None)
    if choice:
        return root / "characters" / choice["file"]
    return front_view(root, person)


def prompt_part(people: list[dict], with_sheets: bool) -> str:
    """What a picture's prompt says about the story's people that are in it."""
    if not people:
        return ""
    described = "; ".join(f"{person['name']} ({person['age']} {person['gender']}): {person['look']}" for person in people)
    keep = (
        " Each of them has a reference image that shows that ONE person. Use the reference image ONLY for the face shape, hair, skin and clothes. "
        "Draw each person exactly ONCE, with the facial expression, pose and camera angle this moment of the story needs; never copy the reference's standing pose, its calm or smiling face, or a sheet layout."
    ) if with_sheets else ""
    return f"The people of the story in this picture always look exactly like this: {described}.{keep}"


# ---------------------------------------------------------------- voices
def split_speech(text: str, speaker: str) -> list[tuple[str, str]]:
    """A line as (who, words) parts: the quoted words belong to `speaker`, everything else to the narrator. A line without a quote is one narrator part."""
    parts: list[tuple[str, str]] = []
    position = 0
    for match in QUOTE.finditer(text):
        before = text[position:match.start()].strip()
        if re.search(r"\w", before):
            parts.append(("narrator", before))
        parts.append((speaker, match.group(1).strip()))
        position = match.end()
    rest = text[position:].strip()
    if re.search(r"\w", rest):
        parts.append(("narrator", rest))
    return parts or [("narrator", text)]


def voice_for(people: list[dict], narrator_voice: str, male: list[str], female: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """(voice name, gender) of every character: a different voice for each one, never the narrator's."""
    voices, genders = {}, {}
    used = {"male": 0, "female": 0}
    pools = {"male": [v for v in male if v != narrator_voice] or male or [narrator_voice], "female": [v for v in female if v != narrator_voice] or female or [narrator_voice]}
    for person in people:
        gender = person.get("gender", "male") if person.get("gender") in pools else "male"
        voices[person["id"]] = pools[gender][used[gender] % len(pools[gender])]
        genders[person["id"]] = gender
        used[gender] += 1
    return voices, genders
