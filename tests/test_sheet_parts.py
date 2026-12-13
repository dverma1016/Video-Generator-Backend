"""The character sheet is only a catalogue: every picture gets the ONE drawing its moment needs, never the whole sheet."""
import json

from PIL import Image, ImageDraw

from app.services import cast as casting
from app.services import picture_check


def draw_sheet(path):
    """A small fake sheet: a tall front figure, two heads and a kneeling figure, on light grey."""
    image = Image.new("RGB", (1344, 768), (230, 230, 230))
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 40, 220, 420), fill=(40, 60, 90))  # front view
    draw.ellipse((420, 300, 560, 440), fill=(200, 140, 110))  # head 1
    draw.ellipse((640, 300, 780, 440), fill=(200, 140, 110))  # head 2
    draw.rectangle((1000, 500, 1200, 720), fill=(40, 60, 90))  # kneeling body
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def test_each_drawing_is_cut_out_named_and_picked_for_its_moment(tmp_path):
    person = {"id": "maurice", "name": "Maurice"}
    draw_sheet(casting.sheet_path(tmp_path, person))
    answer = {"parts": [
        {"number": 1, "framing": "full_body", "view": "front", "expression": "neutral", "pose": "standing", "props": False},
        {"number": 2, "framing": "head", "view": "front", "expression": "happy", "pose": "other", "props": False},
        {"number": 3, "framing": "head", "view": "front", "expression": "frightened", "pose": "other", "props": False},
        {"number": 4, "framing": "full_body", "view": "side", "expression": "sad", "pose": "crouching", "props": False},
    ]}
    asked = []
    ask = lambda picture, prompt: asked.append(picture) or answer  # noqa: E731
    parts = casting.sheet_parts(tmp_path, person, ask)
    assert len(parts) == 4 and all((tmp_path / "characters" / p["file"]).is_file() for p in parts)
    assert casting.pick_reference(tmp_path, person, "terrified, wide eyes", "clinging to the raft", close_up=True, ask=ask).name == parts[2]["file"]
    assert casting.pick_reference(tmp_path, person, "exhausted", "kneeling on the raft", ask=ask).name == parts[3]["file"]  # "crouching" is close enough to kneeling
    assert casting.pick_reference(tmp_path, person, "calm", "standing on deck", ask=ask).name == parts[0]["file"]
    assert len(asked) == 1  # named once, then kept
    saved = json.loads(casting.parts_path(tmp_path, person).read_text(encoding="utf-8"))
    assert saved["named"] is True


def test_a_back_view_or_a_drawing_with_a_prop_is_never_sent(tmp_path):
    person = {"id": "anna", "name": "Anna"}
    draw_sheet(casting.sheet_path(tmp_path, person))
    answer = {"parts": [
        {"number": 1, "framing": "full_body", "view": "back", "expression": "neutral", "pose": "standing", "props": False},
        {"number": 2, "framing": "head", "view": "front", "expression": "neutral", "pose": "other", "props": False},
        {"number": 3, "framing": "head", "view": "front", "expression": "sad", "pose": "other", "props": False},
        {"number": 4, "framing": "full_body", "view": "front", "expression": "sad", "pose": "sitting", "props": True},
    ]}
    pick = casting.pick_reference(tmp_path, person, "sad", "sitting on a bench", ask=lambda p, q: answer)
    names = {p["file"] for p in casting.sheet_parts(tmp_path, person)}
    assert pick is not None and pick.name not in (sorted(names)[0], sorted(names)[3])  # neither the back view nor the bench drawing
    assert pick != casting.sheet_path(tmp_path, person)


def test_without_a_namer_only_the_front_view_is_used_never_the_sheet(tmp_path):
    person = {"id": "lee", "name": "Lee"}
    draw_sheet(casting.sheet_path(tmp_path, person))
    pick = casting.pick_reference(tmp_path, person, "frightened", "running", close_up=True, ask=None)
    assert pick != casting.sheet_path(tmp_path, person) and casting.reference_of(tmp_path, person) != casting.sheet_path(tmp_path, person)


def test_the_checker_reports_the_small_body_mistakes():
    for problem in ("the man has three arms", "a hand coming out of his back", "his head is cut off by the frame", "eyes are different sizes", "cross-eyed", "extra foot"):
        assert picture_check.is_clear(problem), problem
    for fine in ("body cropped at the waist", "legs cut off by frame", "slightly different pose"):
        assert not picture_check.is_clear(fine), fine
