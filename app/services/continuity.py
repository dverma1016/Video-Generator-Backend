"""Story continuity: what every picture must keep true about the story at its moment.

Every picture is drawn on its own, so without help the model forgets the story: a man trapped under a rock stands free in the next picture,
and a crying mother smiles because her character reference smiles. This module reads the whole script once (after the cast is known) and writes
`script["continuity"]`:

- `lasting`: visible facts that start at one beat and stay true until a later beat (trapped under a boulder, a bandaged arm, muddy torn clothes,
  a flooded village, night, rain). A fact is carried into EVERY picture from its first beat to its last one, so nothing disappears by itself.
- `moments`: for every beat that shows a person (a story character or the host), the feeling of the picture and each shown person's face and body.
  A face smiles only in a truly happy moment.

The picture prompt gets these facts (`prompt_part`), and the strict picture check gets them too (`check_part`), so a smiling face in a sad moment
or a vanished boulder is found and the picture is made again. A problem here never stops the video: the pictures are then made as before."""
import re

from pydantic import BaseModel

CHUNK = 30  # beats per question for the moments (a long video has 120+ beats; one huge answer is often cut off by the free models)
MAX_LASTING = 30
HAPPY = re.compile(r"\b(happy|joy|joyful|smil|laugh|grin|cheer|delight|excited|proud|relieved|playful|amused|celebrat)", re.I)


class Lasting(BaseModel):
    who: str = ""  # the character's name it belongs to, or "" when it is about the place or the world
    what: str  # the visible fact in English, for example "his legs are pinned under a huge grey boulder"
    start: int  # the first beat it is true
    end: int = 0  # the last beat it is still true; 0 = until the end of the video


class LastingList(BaseModel):
    lasting: list[Lasting] = []


class Shown(BaseModel):
    who: str  # the character's name (or the host's name)
    face: str  # the facial expression, in English
    body: str  # the pose and what the body does, in English


class Moment(BaseModel):
    beat: int
    feeling: str  # the emotional tone of the picture in a few words (grief, rising fear, quiet hope, pure joy...)
    people: list[Shown] = []


class Moments(BaseModel):
    moments: list[Moment] = []


LASTING_PROMPT = f"""You are the continuity supervisor of an animated story video. Every picture of the video is drawn separately, so the illustrator forgets what happened before.
You get the narration beat by beat (number: line | PICTURE: what the picture shows) and the list of characters.
List the VISIBLE facts that begin at one beat and must stay visible in the later pictures until the story says they change (at most {MAX_LASTING}):
- a character's physical situation: trapped, pinned under something, stuck, tied up, locked in, hanging, lying injured, unconscious, dead, in water
- a character's body and clothes: wounds, bandages, blood, a broken leg, a limp, torn, wet, muddy or burned clothes, a lost shoe, tears on the face, grown older
- what a character keeps carrying or wearing: a baby, a lamp, a stick, a bag, a helmet
- the place and the world: a fallen rock or tree, a collapsed wall, a fire, smoke, flood water, a broken bridge, a destroyed house, rain, snow, night, storm
For each fact: `who` (the character's English name exactly as listed, or "" for the place or the world), `what` (one short English sentence a painter can draw, 6 to 20 words),
`start` (the beat where it begins) and `end` (the last beat where it is still true: the beat just BEFORE the narration says it ends, for example the beat before he is pulled free; 0 when it lasts to the end of the video).
Think carefully: a man pinned under a boulder stays pinned in every beat until the beat that says he got free, even when that beat is far away.
A fact always lasts SEVERAL beats (`end` is later than `start`, or 0). NEVER list what only one picture shows, and NEVER list the normal scenery of a place
(a hut, trees, a classroom, a boat on the sea): only CHANGES that the story causes and that stay (damage, injuries, dirt, torn or wet clothes, something carried,
something broken or fallen), and weather or time of day that goes on over several beats. For a fact about a place, `end` is the last beat in which the story is still in that place.
No feelings (they are handled separately). An explainer without such facts returns an empty list. Reply with JSON only."""

MOMENTS_PROMPT = """You are the acting coach of an animated story video. Every picture is drawn separately; you tell the illustrator how each person in it must look AT THIS MOMENT of the story.
You get the characters, the lasting facts (true from beat `start` to beat `end`, 0 = to the end) and a part of the narration (number: line | PICTURE: what it shows | HOST: what the host does | SHOWN: who is in the picture).
For EVERY beat that has a SHOWN part (no beat may be left out), give:
- `feeling`: the emotional tone of the picture in 2 to 5 English words, true to what is happening in the story right now (grief, rising fear, desperate struggle, quiet hope, pure joy...).
- `people`: each person of its SHOWN part: `who` (the English name as listed), `face` (the exact facial expression: eyes, eyebrows, mouth, tears, 6 to 15 words) and `body` (pose and what the body does, 6 to 20 words).
Rules:
- A person smiles or laughs ONLY in a truly happy moment. In fear, pain, danger, grief, worry, anger, shock or a serious moment the mouth NEVER smiles.
- The face follows the story, not the person's usual mood: a cheerful hero who has just lost his home looks devastated.
- The body must agree with the lasting facts of that beat: a person pinned under a rock is still lying pinned under it; a person with a broken leg cannot run; wet clothes stay wet.
- Keep a person's state flowing from beat to beat; change it only when the narration changes it.
Beats without a SHOWN part get no answer. Reply with JSON only."""


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


def _story_lines(beats: list[dict], host: str = "", shown: dict[int, list[str]] | None = None) -> list[str]:
    lines = []
    for beat in beats:
        line = f"{beat['number']}: {' '.join(str(beat.get('text', '')).split())[:260]} | PICTURE: {' '.join(str(beat.get('image_prompt', '')).split())[:220]}"
        if host and beat.get("bink", "none") not in ("", "none"):
            line += f" | HOST: {' '.join(str(beat['bink']).split())[:120]}"
        if shown and shown.get(beat["number"]):
            line += f" | SHOWN: {', '.join(shown[beat['number']])}"
        lines.append(line)
    return lines


def shown_in(script: dict, beat: dict, host: str = "") -> list[str]:
    """The names of the people this beat's picture shows: the story's characters it draws, and the host when he is in it."""
    from .cast import people_in_picture
    names = [person["name"] for person in people_in_picture(script, beat)]
    if host and beat.get("bink", "none") not in ("", "none"):
        names.append(host)
    return names


def _characters(people: list[dict], host: str, host_look: str) -> str:
    rows = [f"- {person['name']} ({person.get('age', 'adult')} {person.get('gender', 'male')}), seen in beats {person.get('beats', [])}" for person in people]
    if host:
        rows.append(f"- {host}: the cartoon host of the channel ({host_look[:120]}), seen in the beats that have a HOST part")
    return "CHARACTERS:\n" + ("\n".join(rows) or "(none)")


def needed(script: dict, beats: list[dict]) -> bool:
    """Continuity matters when people are seen: the story's characters or the host."""
    return bool((script.get("cast") or {}).get("people")) or any(beat.get("bink", "none") not in ("", "none") for beat in beats)


def build(script: dict, beats: list[dict], providers, host: str = "", host_look: str = "") -> dict:
    """{'lasting': [...], 'moments': {beat number: {feeling, people: [{who, face, body}]}}}. Raises when no model could answer the first question."""
    from .llm import ask_json
    people = (script.get("cast") or {}).get("people", [])
    has_host = host if any(beat.get("bink", "none") not in ("", "none") for beat in beats) else ""
    names = {_norm(person["name"]) for person in people} | ({_norm(host)} if has_host else set())
    numbers = [beat["number"] for beat in beats]
    story = "\n".join(_story_lines(beats, has_host))
    head = _characters(people, has_host, host_look)

    found = LastingList()
    last: Exception | None = None
    for _ in range(3):  # the free models sometimes answer with a broken JSON: ask again
        try:
            found = LastingList.model_validate_json(ask_json(providers, LASTING_PROMPT, f"{head}\n\nSTORY:\n{story}", LastingList.model_json_schema()))
            last = None
            break
        except (RuntimeError, ValueError) as exc:
            last = exc
    if last is not None:
        raise RuntimeError(f"The story continuity could not be worked out: {str(last)[:160]}")
    lasting = clean_lasting(found.lasting, names, numbers)

    facts = "\n".join(f"- {item['who'] or 'the place'}: {item['what']} (beats {item['start']} to {item['end'] or 'the end'})" for item in lasting) or "(none)"
    shown = {beat["number"]: shown_in(script, beat, has_host) for beat in beats}
    lines = _story_lines(beats, has_host, shown)
    moments: dict[str, dict] = {}
    for first in range(0, len(lines), CHUNK):
        wanted = {number for number in numbers[first:first + CHUNK] if shown[number]}
        if not wanted:
            continue
        part = "\n".join(lines[first:first + CHUNK])
        for _ in range(3):  # ask again for the beats a short answer left out
            todo = wanted - {int(n) for n in moments}
            if not todo:
                break
            question = f"{head}\n\nLASTING FACTS:\n{facts}\n\nNARRATION PART:\n{part}\n\nAnswer for exactly these beats: {sorted(todo)}"
            try:
                answer = Moments.model_validate_json(ask_json(providers, MOMENTS_PROMPT, question, Moments.model_json_schema()))
            except (RuntimeError, ValueError):
                continue
            moments.update(clean_moments(answer.moments, names, todo))
    return {"lasting": lasting, "moments": dict(sorted(moments.items(), key=lambda item: int(item[0])))}


def clean_lasting(items: list[Lasting], names: set[str], numbers: list[int]) -> list[dict]:
    if not numbers:
        return []
    first, final = min(numbers), max(numbers)
    kept, seen = [], set()
    for item in items:
        what = " ".join(item.what.split())[:200]
        who = item.who.strip()
        if not what or (who and _norm(who) not in names):
            continue
        start = min(max(item.start, first), final)
        end = 0 if item.end <= 0 or item.end >= final else item.end
        if end and end <= start:  # true in one picture only: that is the scene's own business, not a lasting fact
            continue
        key = (_norm(who), what.lower(), start)
        if key in seen:
            continue
        seen.add(key)
        kept.append({"who": who, "what": what, "start": start, "end": end})
    return kept[:MAX_LASTING]


def clean_moments(items: list[Moment], names: set[str], numbers: set[int]) -> dict[str, dict]:
    moments = {}
    for item in items:
        if item.beat not in numbers:
            continue
        shown = [{"who": person.who.strip(), "face": " ".join(person.face.split())[:160], "body": " ".join(person.body.split())[:200]}
                 for person in item.people if _norm(person.who) in names and (person.face.strip() or person.body.strip())]
        feeling = " ".join(item.feeling.split())[:60]
        if shown or feeling:
            moments[str(item.beat)] = {"feeling": feeling, "people": shown}
    return moments


# ---------------------------------------------------------------- using it
def lasting_at(script: dict, number: int, who: list[str] | None = None) -> list[dict]:
    """The lasting facts true at this beat: the place's facts, and the facts of the people in `who` (all people when None)."""
    names = None if who is None else {_norm(name) for name in who}
    facts = []
    for item in (script.get("continuity") or {}).get("lasting", []):
        if item["start"] <= number and (not item.get("end") or number <= item["end"]):
            if not item["who"] or names is None or _norm(item["who"]) in names:
                facts.append(item)
    return facts


def moment(script: dict, number: int) -> dict:
    return ((script.get("continuity") or {}).get("moments") or {}).get(str(number)) or {}


def face_of(script: dict, number: int, who: str) -> str:
    """The expression of one person at this beat ('' when unknown), used to pick the host's matching pose picture."""
    for person in moment(script, number).get("people", []):
        if _norm(person["who"]) == _norm(who):
            return person["face"]
    return ""


def body_of(script: dict, number: int, who: str) -> str:
    """What one person's body does at this beat ('' when unknown), used to pick the matching pose drawing of their sheet."""
    for person in moment(script, number).get("people", []):
        if _norm(person["who"]) == _norm(who):
            return person.get("body", "")
    return ""


def is_happy(text: str) -> bool:
    return bool(HAPPY.search(text or ""))


def prompt_part(script: dict, number: int, who: list[str]) -> str:
    """What the picture prompt of this beat must keep true: the lasting facts, the feeling and every shown person's face and body."""
    facts = lasting_at(script, number, who)
    now = moment(script, number)
    names = {_norm(name) for name in who}
    people = [person for person in now.get("people", []) if _norm(person["who"]) in names]
    parts = []
    if facts:
        parts.append("STORY CONTINUITY - these things already happened and MUST still be clearly visible in this picture: "
                     + "; ".join(f"{item['who'] + ': ' if item['who'] else ''}{item['what']}" for item in facts) + ". When the scene text seems to say otherwise, these facts win.")
    if now.get("feeling"):
        parts.append(f"The feeling of this moment: {now['feeling']}.")
    for person in people:
        parts.append(f"{person['who']} right now - face: {person['face']}; body: {person['body']}.")
    if people and not is_happy(f"{now.get('feeling', '')} {' '.join(p['face'] for p in people)}"):
        parts.append("Nobody in this picture smiles or laughs: the faces show exactly the feeling written here, never a happy or neutral smile copied from a reference image.")
    return " ".join(parts)


def check_part(script: dict, number: int, who: list[str]) -> str:
    """What the strict picture check must also make sure of at this beat."""
    facts = lasting_at(script, number, who)
    now = moment(script, number)
    names = {_norm(name) for name in who}
    people = [person for person in now.get("people", []) if _norm(person["who"]) in names]
    lines = []
    if facts:
        lines.append("MUST STILL BE TRUE (from earlier in the story): " + "; ".join(f"{item['who'] + ': ' if item['who'] else ''}{item['what']}" for item in facts) + ".")
    if people:
        sad = not is_happy(f"{now.get('feeling', '')} {' '.join(p['face'] for p in people)}")
        lines.append(f"REQUIRED FEELING: {now.get('feeling') or 'as described'}. " + "; ".join(f"{p['who']}'s face: {p['face']}" for p in people)
                     + (". Nobody may smile or laugh here." if sad else "."))
    return "\n".join(lines) + ("\n" if lines else "")
